using System.Globalization;
using System.Text;

public static class ProductRoutes
{
    public static void MapProductRoutes(this WebApplication app)
    {
        // ─── GET /api/products/ (paginado) ───
        app.MapGet("/api/products/", (HttpContext ctx, int? page, int? page_size) =>
        {
            var (_, companyId, _) = TenantIsolation.GetCurrentUser(ctx);
            var limit = Math.Clamp(page_size ?? 20, 1, 100);
            var offset = ((page ?? 1) - 1) * limit;

            using var conn = Db.GetConnection();
            var items = ProductQueries.ListarActivos(conn, companyId, limit, offset);
            var total = ProductQueries.ContarActivos(conn, companyId);

            return Results.Ok(new { count = total, results = items });
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        // ─── POST /api/products/ ───
        app.MapPost("/api/products/", (ProductRequest req, HttpContext ctx) =>
        {
            var (userId, companyId, _) = TenantIsolation.GetCurrentUser(ctx);
            using var conn = Db.GetConnection();

            if (ProductQueries.ExisteSku(conn, companyId, req.sku))
                return Results.BadRequest(new { sku = new[] { "Ya existe un producto con ese SKU." } });

            // Validar warehouse pertenezca a la compañía
            int? wid = null;
            if (req.warehouse_id.HasValue)
            {
                var w = WarehouseQueries.ObtenerPorId(conn, companyId, req.warehouse_id.Value);
                if (w == null) return Results.BadRequest(new { warehouse_id = new[] { "Bodega no encontrada." } });
                wid = req.warehouse_id.Value;
            }

            using var tx = conn.BeginTransaction();
            try
            {
                var id = ProductQueries.Crear(conn, tx, companyId, req.sku, req.name, req.description,
                    req.price, req.cost ?? 0, req.stock ?? 0, req.tax_type ?? "standard",
                    req.product_type ?? "product", wid);

                tx.Commit();

                AuditQueries.LogAction(conn, companyId, userId,
                    action: "product.created", objectType: "Product", objectId: id,
                    detailJson: $"{{\"sku\":\"{req.sku}\",\"name\":\"{req.name}\"}}");

                return Results.Created($"/api/products/{id}/", new { id });
            }
            catch (Exception ex)
            {
                tx.Rollback();
                Console.WriteLine($"[ERROR PRODUCT CREATE] {ex}");
                return Results.Problem("Error al crear producto.");
            }
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        // ─── GET /api/products/{id}/ ───
        app.MapGet("/api/products/{id:int}/", (int id, HttpContext ctx) =>
        {
            var (_, companyId, _) = TenantIsolation.GetCurrentUser(ctx);
            using var conn = Db.GetConnection();
            var p = ProductQueries.ObtenerPorId(conn, companyId, id);
            return p == null ? Results.NotFound(new { detail = "Producto no encontrado." }) : Results.Ok(p);
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        // ─── PUT /api/products/{id}/ ───
        app.MapPut("/api/products/{id:int}/", (int id, ProductRequest req, HttpContext ctx) =>
        {
            var (userId, companyId, _) = TenantIsolation.GetCurrentUser(ctx);
            using var conn = Db.GetConnection();

            var existing = ProductQueries.ObtenerPorId(conn, companyId, id);
            if (existing == null) return Results.NotFound(new { detail = "Producto no encontrado." });

            if (ProductQueries.ExisteSku(conn, companyId, req.sku, id))
                return Results.BadRequest(new { sku = new[] { "Ya existe un producto con ese SKU." } });

            int? wid = null;
            if (req.warehouse_id.HasValue)
            {
                var w = WarehouseQueries.ObtenerPorId(conn, companyId, req.warehouse_id.Value);
                if (w == null) return Results.BadRequest(new { warehouse_id = new[] { "Bodega no encontrada." } });
                wid = req.warehouse_id.Value;
            }

            if (!ProductQueries.Actualizar(conn, companyId, id, req.sku, req.name, req.description,
                req.price, req.cost ?? 0, req.stock ?? 0, req.tax_type ?? "standard",
                req.product_type ?? "product", wid))
                return Results.NotFound(new { detail = "Producto no encontrado." });

            AuditQueries.LogAction(conn, companyId, userId,
                action: "product.updated", objectType: "Product", objectId: id);

            return Results.Ok(new { message = "Producto actualizado." });
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        // ─── DELETE /api/products/{id}/ (soft delete) ───
        app.MapDelete("/api/products/{id:int}/", (int id, HttpContext ctx) =>
        {
            var (userId, companyId, _) = TenantIsolation.GetCurrentUser(ctx);
            using var conn = Db.GetConnection();

            var existing = ProductQueries.ObtenerPorId(conn, companyId, id);
            if (existing == null) return Results.NotFound(new { detail = "Producto no encontrado." });

            if (ProductQueries.TieneHistorialFacturas(conn, companyId, id))
                return Results.BadRequest(new { detail = "No se puede eliminar: el producto tiene historial de facturas." });

            if (!ProductQueries.Desactivar(conn, companyId, id))
                return Results.NotFound(new { detail = "Producto no encontrado." });

            AuditQueries.LogAction(conn, companyId, userId,
                action: "product.deactivated", objectType: "Product", objectId: id);

            return Results.Ok(new { message = "Producto desactivado." });
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");

        // ─── POST /api/products/import/ (preview o confirm) ───
        app.MapPost("/api/products/import/", async (HttpContext ctx, bool? confirm, IFormFile file) =>
        {
            var (userId, companyId, role) = TenantIsolation.GetCurrentUser(ctx);
            TenantIsolation.RequireAdmin(role); // requiere admin según spec

            if (file == null || file.Length == 0)
                return Results.BadRequest(new { detail = "Archivo requerido." });

            if (file.Length > 5 * 1024 * 1024)
                return Results.BadRequest(new { detail = "Archivo mayor a 5 MB." });

            var ext = Path.GetExtension(file.FileName).ToLowerInvariant();
            if (ext != ".csv" && ext != ".xlsx")
                return Results.BadRequest(new { detail = "Formato no soportado. Use .csv o .xlsx" });

            // Parsear (solo CSV por ahora; XLSX se puede agregar después)
            if (ext == ".xlsx")
                return Results.BadRequest(new { detail = "XLSX aún no implementado. Use CSV." });

            using var reader = new StreamReader(file.OpenReadStream(), Encoding.UTF8);
            var content = await reader.ReadToEndAsync();
            var (validRows, errorRows, preview) = ParsearCsvPreview(content, companyId);

            if (confirm != true)
            {
                // FASE 1: Preview — sin escritura en DB
                return Results.Ok(new { valid_rows = validRows.Count, error_rows = errorRows.Count, preview });
            }

            // FASE 2: Confirm — escribir en DB
            using var conn = Db.GetConnection();
            using var tx = conn.BeginTransaction();

            int imported = 0, skipped = 0, errors = 0;
            try
            {
                foreach (var row in validRows)
                {
                    // Doble-check SKU único dentro de la transacción
                    if (ProductQueries.ExisteSku(conn, companyId, row.sku))
                    {
                        skipped++;
                        continue;
                    }

                    var wid = string.IsNullOrWhiteSpace(row.warehouse_name)
                        ? null
                        : WarehouseQueries.ObtenerIdPorNombre(conn, companyId, row.warehouse_name);

                    ProductQueries.Crear(conn, tx, companyId, row.sku, row.name, row.description,
                        row.price, row.cost, row.stock, row.tax_type, row.product_type, wid);
                    imported++;
                }

                tx.Commit();

                AuditQueries.LogAction(conn, companyId, userId,
                    action: "product.imported",
                    objectType: "Product",
                    detailJson: $"{{\"imported\":{imported},\"skipped\":{skipped},\"errors\":{errorRows.Count}}}");

                return Results.Created("/api/products/", new { imported, skipped, errors = errorRows.Count });
            }
            catch (Exception ex)
            {
                tx.Rollback();
                Console.WriteLine($"[ERROR PRODUCT IMPORT] {ex}");
                return Results.Problem("Error al importar productos.");
            }
        })
        .RequireAuthorization()
        .RequireRateLimiting("user")
        .DisableAntiforgery(); // Minimal APIs + file upload

        // ─── GET /api/products/import/template/ ───
        app.MapGet("/api/products/import/template/", (HttpContext ctx) =>
        {
            TenantIsolation.RequireAdmin(TenantIsolation.GetCurrentUser(ctx).role);

            var csv = "sku,name,description,price,cost,stock,tax_type,product_type,warehouse_name\n" +
                      "PROD001,Producto Ejemplo,Descripción opcional,10.00,5.00,100,standard,product,Bodega Principal";

            return Results.File(Encoding.UTF8.GetBytes(csv), "text/csv", "productos_template.csv");
        })
        .RequireAuthorization()
        .RequireRateLimiting("user");
    }

    // ─── Helpers CSV ───
    private static (List<ImportProductRow> valid, List<ImportProductRow> errors, List<object> preview) ParsearCsvPreview(string content, int companyId)
    {
        var validRows = new List<ImportProductRow>();
        var errorRows = new List<ImportProductRow>();
        var preview = new List<object>();
        var lines = content.Split('\n', StringSplitOptions.RemoveEmptyEntries);

        if (lines.Length < 2) return (validRows, errorRows, preview);

        for (int i = 1; i < lines.Length; i++) // saltar header
        {
            var rawLine = lines[i].Trim();
            if (string.IsNullOrEmpty(rawLine)) continue;

            var parts = ParseCsvLine(rawLine);
            if (parts.Length < 5)
            {
                errorRows.Add(new ImportProductRow { row_number = i, errors = new List<string> { "Columnas insuficientes" } });
                continue;
            }

            var row = new ImportProductRow
            {
                row_number = i,
                sku = Sanitize(parts[0]),
                name = Sanitize(parts[1]),
                description = parts.Length > 2 ? Sanitize(parts[2]) : null,
                price = ParseDecimal(parts[3]),
                cost = parts.Length > 4 ? ParseDecimal(parts[4]) : 0,
                stock = parts.Length > 5 ? ParseInt(parts[5]) : 0,
                tax_type = parts.Length > 6 ? Sanitize(parts[6]).ToLowerInvariant() : "standard",
                product_type = parts.Length > 7 ? Sanitize(parts[7]).ToLowerInvariant() : "product",
                warehouse_name = parts.Length > 8 ? Sanitize(parts[8]) : null
            };

            // Validaciones
            if (string.IsNullOrWhiteSpace(row.sku)) row.errors.Add("SKU vacío");
            if (string.IsNullOrWhiteSpace(row.name)) row.errors.Add("Nombre vacío");
            if (row.price < 0) row.errors.Add("Precio negativo");
            if (row.cost < 0) row.errors.Add("Costo negativo");
            if (row.stock < 0) row.errors.Add("Stock negativo");
            if (row.product_type != "product" && row.product_type != "service")
                row.errors.Add("product_type debe ser 'product' o 'service'");
            if (row.tax_type != "standard" && row.tax_type != "zero" && row.tax_type != "exempt")
                row.errors.Add("tax_type debe ser standard, zero o exempt");

            if (row.errors.Count > 0)
                errorRows.Add(row);
            else
                validRows.Add(row);

            preview.Add(new
            {
                row.row_number,
                row.sku,
                row.name,
                row.price,
                row.stock,
                row.tax_type,
                row.product_type,
                row.warehouse_name,
                valid = row.errors.Count == 0,
                errors = row.errors
            });
        }

        return (validRows, errorRows, preview);
    }

    private static string[] ParseCsvLine(string line)
    {
        // Parser básico CSV (sin comas dentro de comillas por simplicidad)
        return line.Split(',');
    }

    private static string Sanitize(string? value)
    {
        if (string.IsNullOrWhiteSpace(value)) return "";
        value = value.Trim();
        // Protección contra formula injection
        if (value.Length > 0 && "=+-@\t\r".Contains(value[0]))
            value = "'" + value;
        return value;
    }

    private static decimal ParseDecimal(string? s)
    {
        if (string.IsNullOrWhiteSpace(s)) return 0;
        s = s.Trim().Replace(',', '.');
        return decimal.TryParse(s, NumberStyles.Any, CultureInfo.InvariantCulture, out var d) ? d : -1;
    }

    private static int ParseInt(string? s)
    {
        if (string.IsNullOrWhiteSpace(s)) return 0;
        return int.TryParse(s.Trim(), out var i) ? i : -1;
    }
}

public record ProductRequest(
    string sku,
    string name,
    string? description,
    decimal price,
    decimal? cost,
    int? stock,
    string? tax_type,
    string? product_type,
    int? warehouse_id);