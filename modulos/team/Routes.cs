using Npgsql;
public static class TeamRoutes
{
    public static void MapTeamRoutes(this WebApplication app)
    {
        // ─── GET /api/team/ ───
        app.MapGet("/api/team/", (HttpContext ctx) =>
        {
            var (_, companyId, role) = TenantIsolation.GetCurrentUser(ctx);
            TenantIsolation.RequireAdmin(role);

            using var conn = Db.GetConnection();
            var members = TeamQueries.ListarMiembros(conn, companyId);
            return Results.Ok(members);
        })
        .RequireAuthorization().RequireRateLimiting("user");;

        // ─── POST /api/team/invite/ ───
        app.MapPost("/api/team/invite/", (InviteRequest req, HttpContext ctx) =>
        {
            var (userId, companyId, role) = TenantIsolation.GetCurrentUser(ctx);
            TenantIsolation.RequireAdmin(role);

            using var conn = Db.GetConnection();

            // Validar que el email no esté ya en la compañía
            if (TeamQueries.ExisteEmailEnCompania(conn, req.email, companyId))
                return Results.BadRequest(new { detail = "El email ya pertenece a un miembro del equipo." });

            // Generar token de invitación (GUID simple, suficiente para MVP)
            var token = Guid.NewGuid().ToString("N");
            var expiresAt = DateTime.UtcNow.AddDays(7);

            using var tx = conn.BeginTransaction();
            try
            {
                TeamQueries.InsertarInvitacion(conn, tx, companyId, req.name, req.email, req.role, token, expiresAt);
                tx.Commit();

                // En desarrollo, logueamos el link a consola (no hay SMTP aún)
                var inviteLink = $"/auth/accept-invite?token={token}";
                Console.WriteLine($"[INVITACIÓN] Enviar a {req.email}: {inviteLink}");

                // Audit
                AuditQueries.LogAction(conn, companyId, userId,
                    action: "team.invited",
                    objectType: "Invitation",
                    detailJson: $"{{\"email\":\"{req.email}\",\"role\":\"{req.role}\"}}");

                return Results.Ok(new { message = "Invitación enviada.", token = token });
            }
            catch (Exception ex)
            {
                tx.Rollback();
                Console.WriteLine($"[ERROR INVITACIÓN] {ex}");
                return Results.Problem("Error al enviar la invitación.");
            }
        })
        .RequireAuthorization()
        .RequireRateLimiting("auth");

        // ─── DELETE /api/team/{user_id}/ ───
        app.MapDelete("/api/team/{user_id:int}/", (int user_id, HttpContext ctx) =>
        {
            var (adminUserId, companyId, role) = TenantIsolation.GetCurrentUser(ctx);
            TenantIsolation.RequireAdmin(role);

            // No puede desactivarse a sí mismo
            if (adminUserId == user_id)
                return Results.BadRequest(new { detail = "No puedes desactivar tu propia cuenta." });

            using var conn = Db.GetConnection();

            if (!TeamQueries.DesactivarUsuario(conn, user_id, companyId))
                return Results.NotFound(new { detail = "Miembro no encontrado." });

            AuditQueries.LogAction(conn, companyId, adminUserId,
                action: "team.deactivated",
                objectType: "User",
                objectId: user_id);

            return Results.Ok(new { message = "Miembro desactivado." });
        })
        .RequireAuthorization().RequireRateLimiting("user");;

        // ─── POST /api/team/{user_id}/reactivate/ ───
        app.MapPost("/api/team/{user_id:int}/reactivate/", (int user_id, HttpContext ctx) =>
        {
            var (adminUserId, companyId, role) = TenantIsolation.GetCurrentUser(ctx);
            TenantIsolation.RequireAdmin(role);

            using var conn = Db.GetConnection();

            if (!TeamQueries.ReactivarUsuario(conn, user_id, companyId))
                return Results.NotFound(new { detail = "Miembro no encontrado." });

            // Generar nueva invitación para que establezca contraseña
            var token = Guid.NewGuid().ToString("N");
            var expiresAt = DateTime.UtcNow.AddDays(7);

            // Obtener email del usuario reactivado
            string? email = null;
            using (var cmd = new NpgsqlCommand("SELECT email FROM users WHERE id = @id;", conn))
            {
                cmd.Parameters.AddWithValue("id", user_id);
                email = (string?)cmd.ExecuteScalar();
            }

            if (email != null)
            {
                using var tx = conn.BeginTransaction();
                // Insertar invitación de reactivación
                TeamQueries.InsertarInvitacion(conn, tx, companyId, "", email, "staff", token, expiresAt);
                tx.Commit();

                Console.WriteLine($"[REACTIVACIÓN] Enviar a {email}: /auth/accept-invite?token={token}");
            }

            AuditQueries.LogAction(conn, companyId, adminUserId,
                action: "team.reactivated",
                objectType: "User",
                objectId: user_id);

            return Results.Ok(new { message = "Miembro reactivado. Se envió nueva invitación para establecer contraseña." });
        })
        .RequireAuthorization().RequireRateLimiting("user");;
    }
}

public record InviteRequest(string name, string email, string role);