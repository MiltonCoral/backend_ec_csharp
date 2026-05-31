using Npgsql;

public static class WarehouseRoutes
{
    public static void MapWarehouseRoutes(this WebApplication app)
    {
        app.MapGet("/api/warehouses/", (HttpContext ctx) =>
        {
            var (_, companyId, _) = TenantIsolation.GetCurrentUser(ctx);
            using var conn = Db.GetConnection();
            return Results.Ok(WarehouseQueries.Listar(conn, companyId));
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        app.MapPost("/api/warehouses/", (WarehouseRequest req, HttpContext ctx) =>
        {
            var (userId, companyId, _) = TenantIsolation.GetCurrentUser(ctx);
            using var conn = Db.GetConnection();

            using var tx = conn.BeginTransaction();
            try
            {
                var id = WarehouseQueries.Crear(conn, tx, companyId, req.name);
                tx.Commit();

                AuditQueries.LogAction(conn, companyId, userId,
                    action: "warehouse.created", objectType: "Warehouse", objectId: id,
                    detailJson: $"{{\"name\":\"{req.name}\"}}");

                return Results.Created($"/api/warehouses/{id}/", new { id });
            }
            catch (PostgresException pgEx) when (pgEx.SqlState == "23505")
            {
                tx.Rollback();
                return Results.BadRequest(new { detail = "Ya existe una bodega con ese nombre." });
            }
            catch (Exception ex)
            {
                tx.Rollback();
                Console.WriteLine($"[ERROR WAREHOUSE CREATE] {ex}");
                return Results.Problem("Error al crear bodega.");
            }
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        app.MapGet("/api/warehouses/{id:int}/", (int id, HttpContext ctx) =>
        {
            var (_, companyId, _) = TenantIsolation.GetCurrentUser(ctx);
            using var conn = Db.GetConnection();
            var w = WarehouseQueries.ObtenerPorId(conn, companyId, id);
            return w == null ? Results.NotFound(new { detail = "Bodega no encontrada." }) : Results.Ok(w);
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        app.MapPut("/api/warehouses/{id:int}/", (int id, WarehouseRequest req, HttpContext ctx) =>
        {
            var (userId, companyId, _) = TenantIsolation.GetCurrentUser(ctx);
            using var conn = Db.GetConnection();
            try
            {
                if (!WarehouseQueries.Actualizar(conn, companyId, id, req.name))
                    return Results.NotFound(new { detail = "Bodega no encontrada." });

                AuditQueries.LogAction(conn, companyId, userId,
                    action: "warehouse.updated", objectType: "Warehouse", objectId: id);

                return Results.Ok(new { message = "Bodega actualizada." });
            }
            catch (PostgresException pgEx) when (pgEx.SqlState == "23505")
            {
                return Results.BadRequest(new { detail = "Ya existe una bodega con ese nombre." });
            }
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        app.MapDelete("/api/warehouses/{id:int}/", (int id, HttpContext ctx) =>
        {
            var (userId, companyId, _) = TenantIsolation.GetCurrentUser(ctx);
            using var conn = Db.GetConnection();
            if (!WarehouseQueries.Eliminar(conn, companyId, id))
                return Results.NotFound(new { detail = "Bodega no encontrada." });

            AuditQueries.LogAction(conn, companyId, userId,
                action: "warehouse.deleted", objectType: "Warehouse", objectId: id);

            return Results.Ok(new { message = "Bodega eliminada." });
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");
    }
}

public record WarehouseRequest(string name);