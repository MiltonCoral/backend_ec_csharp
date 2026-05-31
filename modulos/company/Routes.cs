public static class CompanyRoutes
{
    public static void MapCompanyRoutes(this WebApplication app)
    {
        // ─── GET /api/company/ ───
        // Cualquier usuario autenticado puede ver su compañía
        app.MapGet("/api/company/", (HttpContext ctx) =>
        {
            var (_, companyId, _) = TenantIsolation.GetCurrentUser(ctx);

            using var conn = Db.GetConnection();
            var company = CompanyQueries.ObtenerCompaniaPorId(conn, companyId);

            if (company == null)
                return Results.NotFound(new { detail = "Compañía no encontrada." });

            return Results.Ok(company);
        })
        .RequireAuthorization().RequireRateLimiting("user");;

        // ─── PUT /api/company/ ───
        // Solo admin puede editar. ruc, plan, country, is_active son read-only.
        app.MapPut("/api/company/", (CompanyUpdateRequest req, HttpContext ctx) =>
        {
            var (userId, companyId, role) = TenantIsolation.GetCurrentUser(ctx);
            TenantIsolation.RequireAdmin(role);

            using var conn = Db.GetConnection();

            // Audit: antes de actualizar
            AuditQueries.LogAction(conn, companyId, userId,
                action: "company.updated",
                objectType: "Company",
                objectId: companyId,
                detailJson: $"{{\"name\":\"{req.name}\"}}");

            CompanyQueries.ActualizarCompania(conn, companyId, req.name, req.address, req.phone);

            return Results.Ok(new { message = "Perfil actualizado." });
        })
        .RequireAuthorization().RequireRateLimiting("user");;
    }
}

public record CompanyUpdateRequest(string name, string address, string phone);