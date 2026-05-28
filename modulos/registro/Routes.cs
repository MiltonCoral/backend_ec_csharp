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

            // 2. Verificar en SRI (reutilizando la lógica)
            var validacionSri = await EcService.VerificarRuc(req.company_ruc);
            if (!(bool)validacionSri["sri_caido"]! && !(bool)validacionSri["valido"]!)
                return Results.BadRequest(new { detail = validacionSri["error"] });

            var razonSocial = validacionSri.ContainsKey("razon_social") ? validacionSri["razon_social"].ToString() : req.company_name;

            // 3. Hashear contraseña
            var hashedPw = AuthUtils.HashPassword(req.owner_password);

            // 4. Transacción e Inserción
            using var tx = conn.BeginTransaction();
            try
            {
                var resultado = RegistroQueries.InsertarEmpresaYUsuario(
                    conn, tx, req.company_name, req.company_ruc, razonSocial!, 
                    req.owner_name, req.owner_email, hashedPw
                );
                
                tx.Commit();
                return Results.Ok(new { user_id = resultado["user_id"], message = "Registro exitoso." });
            }
            catch (Exception)
            {
                tx.Rollback();
                return Results.Problem("Error interno en la base de datos.");
            }
        });
    }
}

// Record para el body del request (C# usa records para DTOs limpios)
public record RegistroRequest(string company_name, string company_ruc, string owner_name, string owner_email, string owner_password);
