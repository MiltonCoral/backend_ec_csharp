using Npgsql;

public static class RegistroRoutes
{
    public static void MapRegistroRoutes(this WebApplication app)
    {
        app.MapPost("/api/auth/register/", async (RegistroRequest req) =>
        {
            using var conn = Db.GetConnection();

            // 1. Verificar email duplicado
            if (RegistroQueries.ExisteEmail(conn, req.owner_email))
                return Results.BadRequest(new { detail = "El correo electrónico ya está registrado." });

            // 2. Verificar en SRI (online — sin validación offline)
            var validacionSri = await EcService.VerificarRuc(req.company_ruc);
            
            // Si el SRI está caído, permitimos registro igual (soft-fail) pero logueamos
            // Si respondió y el RUC es inválido, bloqueamos
             if (!(bool)validacionSri["valido"]!)
            {
                var errorMsg = validacionSri.TryGetValue("error", out var err) ? err?.ToString() : "Validación SRI fallida.";
                return Results.BadRequest(new { detail = errorMsg });
            }
            
            var razonSocial = validacionSri.ContainsKey("razon_social") 
                ? validacionSri["razon_social"].ToString() 
                : req.company_name;

            // 3. Hashear contraseña
            var hashedPw = AuthUtils.HashPassword(req.owner_password);

            // 4. Transacción: Empresa + Usuario + Cuentas contables
            using var tx = conn.BeginTransaction();
            try
            {
                var resultado = RegistroQueries.InsertarEmpresaYUsuario(
                    conn, tx,
                    companyName: req.company_name,
                    ruc: req.company_ruc,
                    razonSocial: razonSocial!,
                    country: "EC",           // Default Ecuador
                    plan: "free",           // Default plan
                    taxRate: 15.00m,        // IVA default Ecuador
                    address: "",
                    phone: "",
                    ownerName: req.owner_name,
                    ownerEmail: req.owner_email,
                    hashedPassword: hashedPw
                );

                tx.Commit();

                return Results.Ok(new
                {
                    user_id = resultado["user_id"],
                    company_id = resultado["company_id"],
                    message = "Registro exitoso."
                });
            }
            catch (PostgresException pgEx) when (pgEx.SqlState == "23505") // unique_violation
            {
                tx.Rollback();
                return Results.BadRequest(new { detail = "El RUC o email ya están registrados." });
            }
            catch (Exception ex)
            {
                tx.Rollback();
                Console.WriteLine("======== ERROR REGISTRO ========");
                Console.WriteLine(ex.ToString());
                Console.WriteLine("================================");
                return Results.Problem($"Error: {ex.Message}");
            }
        })
        .RequireRateLimiting("auth"); // <-- Throttle 10 req/min
    }
}

public record RegistroRequest(
    string company_name,
    string company_ruc,
    string owner_name,
    string owner_email,
    string owner_password);