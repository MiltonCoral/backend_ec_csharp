using Npgsql;

public static class ClientRoutes
{
    public static void MapClientRoutes(this WebApplication app)
    {
        // ─── GET /api/clients/ ───
        app.MapGet("/api/clients/", (HttpContext ctx) =>
        {
            var (_, companyId, _) = TenantIsolation.GetCurrentUser(ctx);

            using var conn = Db.GetConnection();
            var clients = ClientQueries.ListarClientes(conn, companyId);
            return Results.Ok(clients);
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        // ─── POST /api/clients/ ───
        app.MapPost("/api/clients/", (ClientRequest req, HttpContext ctx) =>
        {
            var (userId, companyId, _) = TenantIsolation.GetCurrentUser(ctx);

            using var conn = Db.GetConnection();

            using var tx = conn.BeginTransaction();
            try
            {
                var clientId = ClientQueries.CrearCliente(conn, tx, companyId,
                    req.name, req.identifier_number, req.identifier_type ?? "ruc",
                    req.email, req.phone, req.address);

                tx.Commit();

                AuditQueries.LogAction(conn, companyId, userId,
                    action: "client.created",
                    objectType: "Client",
                    objectId: clientId,
                    detailJson: $"{{\"name\":\"{req.name}\"}}");

                return Results.Created($"/api/clients/{clientId}/", new { id = clientId });
            }
            catch (Exception ex)
            {
                tx.Rollback();
                Console.WriteLine($"[ERROR CLIENT CREATE] {ex}");
                return Results.Problem("Error al crear cliente.");
            }
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        // ─── GET /api/clients/{id}/ ───
        app.MapGet("/api/clients/{id:int}/", (int id, HttpContext ctx) =>
        {
            var (_, companyId, _) = TenantIsolation.GetCurrentUser(ctx);

            using var conn = Db.GetConnection();
            var client = ClientQueries.ObtenerClientePorId(conn, companyId, id);

            if (client == null)
                return Results.NotFound(new { detail = "Cliente no encontrado." });

            return Results.Ok(client);
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        // ─── PUT /api/clients/{id}/ ───
        app.MapPut("/api/clients/{id:int}/", (int id, ClientRequest req, HttpContext ctx) =>
        {
            var (userId, companyId, _) = TenantIsolation.GetCurrentUser(ctx);

            using var conn = Db.GetConnection();

            if (!ClientQueries.ActualizarCliente(conn, companyId, id,
                req.name, req.identifier_number, req.identifier_type ?? "ruc",
                req.email, req.phone, req.address))
            {
                return Results.NotFound(new { detail = "Cliente no encontrado." });
            }

            AuditQueries.LogAction(conn, companyId, userId,
                action: "client.updated",
                objectType: "Client",
                objectId: id,
                detailJson: $"{{\"name\":\"{req.name}\"}}");

            return Results.Ok(new { message = "Cliente actualizado." });
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        // ─── DELETE /api/clients/{id}/ ───
        app.MapDelete("/api/clients/{id:int}/", (int id, HttpContext ctx) =>
        {
            var (userId, companyId, _) = TenantIsolation.GetCurrentUser(ctx);

            using var conn = Db.GetConnection();
            try
            {
                if (!ClientQueries.EliminarCliente(conn, companyId, id))
                    return Results.NotFound(new { detail = "Cliente no encontrado." });

                AuditQueries.LogAction(conn, companyId, userId,
                    action: "client.deleted",
                    objectType: "Client",
                    objectId: id);

                return Results.Ok(new { message = "Cliente eliminado." });
            }
            catch (InvalidOperationException ex)
            {
                return Results.BadRequest(new { detail = ex.Message });
            }
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");
    }
}

public record ClientRequest(
    string name,
    string identifier_number,
    string? identifier_type,
    string? email,
    string? phone,
    string? address);