public static class AcceptInviteRoutes
{
    public static void MapAcceptInviteRoutes(this WebApplication app)
    {
        // ─── POST /api/auth/accept-invite/ ───
        // PÚBLICO: no requiere JWT. El token viene del email de invitación.
        app.MapPost("/api/auth/accept-invite/", (AcceptInviteRequest req) =>
        {
            if (string.IsNullOrWhiteSpace(req.token) || string.IsNullOrWhiteSpace(req.password))
                return Results.BadRequest(new { detail = "Token y contraseña son requeridos." });

            using var conn = Db.GetConnection();

            // 1. Buscar invitación
            var invitacion = TeamQueries.ObtenerInvitacionPorToken(conn, req.token);
            if (invitacion == null)
                return Results.BadRequest(new { detail = "Token de invitación inválido." });

            // 2. Validar expiración
            var expiresAt = (DateTime)invitacion["expires_at"];
            if (expiresAt < DateTime.UtcNow)
                return Results.BadRequest(new { detail = "La invitación ha expirado." });

            // 3. Validar que no haya sido usada
            if (invitacion["used_at"] != null)
                return Results.BadRequest(new { detail = "La invitación ya fue utilizada." });

            var companyId = (int)invitacion["company_id"];
            var email = (string)invitacion["email"];
            var role = (string)invitacion["role"];
            var name = (string)invitacion["name"];

            // 4. Validar que el email no esté ya registrado
            if (RegistroQueries.ExisteEmail(conn, email))
                return Results.BadRequest(new { detail = "El email ya está registrado." });

            // 5. Hashear contraseña y crear usuario
            var hashedPw = AuthUtils.HashPassword(req.password);

            using var tx = conn.BeginTransaction();
            try
            {
                var userId = AcceptInviteQueries.CrearUsuarioDesdeInvitacion(
                    conn, tx, companyId, name, email, hashedPw, role);

                // Marcar invitación como usada
                TeamQueries.MarcarInvitacionUsada(conn, tx, (int)invitacion["id"]);

                tx.Commit();

                // Audit (sin userId aún en el claim, usamos el creado)
                AuditQueries.LogAction(conn, companyId, userId,
                    action: "user.invite_accepted",
                    objectType: "User",
                    objectId: userId,
                    detailJson: $"{{\"email\":\"{email}\"}}");

                return Results.Ok(new
                {
                    user_id = userId,
                    message = "Cuenta activada correctamente."
                });
            }
            catch (Exception ex)
            {
                tx.Rollback();
                Console.WriteLine($"[ERROR ACCEPT INVITE] {ex}");
                return Results.Problem("Error al activar la cuenta.");
            }
        })
        .RequireRateLimiting("auth");
    }
}

public record AcceptInviteRequest(string token, string password);