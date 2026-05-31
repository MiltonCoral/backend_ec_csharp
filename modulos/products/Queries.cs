using Npgsql;

public static class ProductQueries
{
    public static List<Dictionary<string, object>> ListarActivos(NpgsqlConnection conn, int companyId, int limit, int offset)
    {
        var resultados = new List<Dictionary<string, object>>();
        using var cmd = new NpgsqlCommand(@"
            SELECT p.id, p.sku, p.name, p.description, p.price, p.cost, p.stock,
                   p.tax_type, p.product_type, p.is_active, p.warehouse_id, w.name as warehouse_name,
                   p.created_at
            FROM products p
            LEFT JOIN warehouses w ON w.id = p.warehouse_id
            WHERE p.company_id = @cid AND p.is_active = TRUE
            ORDER BY p.id DESC
            LIMIT @limit OFFSET @offset;", conn);
        cmd.Parameters.AddWithValue("cid", companyId);
        cmd.Parameters.AddWithValue("limit", limit);
        cmd.Parameters.AddWithValue("offset", offset);

        using var reader = cmd.ExecuteReader();
        while (reader.Read())
        {
            resultados.Add(MapearProducto(reader));
        }
        return resultados;
    }

    public static int ContarActivos(NpgsqlConnection conn, int companyId)
    {
        using var cmd = new NpgsqlCommand(
            "SELECT COUNT(1) FROM products WHERE company_id = @cid AND is_active = TRUE;", conn);
        cmd.Parameters.AddWithValue("cid", companyId);
        return (int)(long)cmd.ExecuteScalar()!;
    }

    public static Dictionary<string, object>? ObtenerPorId(NpgsqlConnection conn, int companyId, int id)
    {
        using var cmd = new NpgsqlCommand(@"
            SELECT p.id, p.sku, p.name, p.description, p.price, p.cost, p.stock,
                   p.tax_type, p.product_type, p.is_active, p.warehouse_id, w.name as warehouse_name,
                   p.created_at
            FROM products p
            LEFT JOIN warehouses w ON w.id = p.warehouse_id
            WHERE p.id = @id AND p.company_id = @cid LIMIT 1;", conn);
        cmd.Parameters.AddWithValue("id", id);
        cmd.Parameters.AddWithValue("cid", companyId);

        using var reader = cmd.ExecuteReader();
        if (reader.Read()) return MapearProducto(reader);
        return null;
    }

    public static bool ExisteSku(NpgsqlConnection conn, int companyId, string sku, int? excludeId = null)
    {
        var sql = "SELECT 1 FROM products WHERE company_id = @cid AND sku = @sku AND is_active = TRUE";
        if (excludeId.HasValue) sql += " AND id != @excl";
        sql += " LIMIT 1;";

        using var cmd = new NpgsqlCommand(sql, conn);
        cmd.Parameters.AddWithValue("cid", companyId);
        cmd.Parameters.AddWithValue("sku", sku);
        if (excludeId.HasValue) cmd.Parameters.AddWithValue("excl", excludeId.Value);
        return cmd.ExecuteScalar() != null;
    }

    public static bool TieneHistorialFacturas(NpgsqlConnection conn, int companyId, int productId)
    {
        using var cmd = new NpgsqlCommand(@"
            SELECT 1 FROM invoice_lines il
            JOIN invoices i ON i.id = il.invoice_id
            WHERE il.product_id = @pid AND i.company_id = @cid
            LIMIT 1;", conn);
        cmd.Parameters.AddWithValue("pid", productId);
        cmd.Parameters.AddWithValue("cid", companyId);
        return cmd.ExecuteScalar() != null;
    }

    public static int Crear(NpgsqlConnection conn, NpgsqlTransaction tx, int companyId,
        string sku, string name, string? description, decimal price, decimal cost, int stock,
        string taxType, string productType, int? warehouseId)
    {
        const string sql = @"
            INSERT INTO products (company_id, warehouse_id, sku, name, description, price, cost, stock,
                                  tax_type, product_type, is_active)
            VALUES (@cid, @wid, @sku, @name, @desc, @price, @cost, @stock, @tax, @ptype, TRUE)
            RETURNING id;";

        using var cmd = new NpgsqlCommand(sql, conn, tx);
        cmd.Parameters.AddWithValue("cid", companyId);
        cmd.Parameters.AddWithValue("wid", warehouseId ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("sku", sku);
        cmd.Parameters.AddWithValue("name", name);
        cmd.Parameters.AddWithValue("desc", description ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("price", price);
        cmd.Parameters.AddWithValue("cost", cost);
        cmd.Parameters.AddWithValue("stock", productType == "service" ? 0 : stock);
        cmd.Parameters.AddWithValue("tax", taxType);
        cmd.Parameters.AddWithValue("ptype", productType);
        return (int)cmd.ExecuteScalar()!;
    }

    public static bool Actualizar(NpgsqlConnection conn, int companyId, int id,
        string sku, string name, string? description, decimal price, decimal cost, int stock,
        string taxType, string productType, int? warehouseId)
    {
        const string sql = @"
            UPDATE products
            SET sku = @sku, name = @name, description = @desc, price = @price, cost = @cost,
                stock = @stock, tax_type = @tax, product_type = @ptype, warehouse_id = @wid,
                updated_at = NOW()
            WHERE id = @id AND company_id = @cid
            RETURNING id;";

        using var cmd = new NpgsqlCommand(sql, conn);
        cmd.Parameters.AddWithValue("sku", sku);
        cmd.Parameters.AddWithValue("name", name);
        cmd.Parameters.AddWithValue("desc", description ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("price", price);
        cmd.Parameters.AddWithValue("cost", cost);
        cmd.Parameters.AddWithValue("stock", productType == "service" ? 0 : stock);
        cmd.Parameters.AddWithValue("tax", taxType);
        cmd.Parameters.AddWithValue("ptype", productType);
        cmd.Parameters.AddWithValue("wid", warehouseId ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("id", id);
        cmd.Parameters.AddWithValue("cid", companyId);
        return cmd.ExecuteScalar() != null;
    }

    public static bool Desactivar(NpgsqlConnection conn, int companyId, int id)
    {
        const string sql = @"
            UPDATE products SET is_active = FALSE, updated_at = NOW()
            WHERE id = @id AND company_id = @cid RETURNING id;";
        using var cmd = new NpgsqlCommand(sql, conn);
        cmd.Parameters.AddWithValue("id", id);
        cmd.Parameters.AddWithValue("cid", companyId);
        return cmd.ExecuteScalar() != null;
    }

    // ─── Import masivo ───

    public static void ImportarLote(NpgsqlConnection conn, NpgsqlTransaction tx, int companyId,
        List<ImportProductRow> rows)
    {
        foreach (var r in rows)
        {
            var wid = string.IsNullOrWhiteSpace(r.warehouse_name)
                ? null
                : WarehouseQueries.ObtenerIdPorNombre(conn, companyId, r.warehouse_name);

            Crear(conn, tx, companyId, r.sku, r.name, r.description, r.price, r.cost, r.stock,
                r.tax_type, r.product_type, wid);
        }
    }

    private static Dictionary<string, object> MapearProducto(NpgsqlDataReader reader)
    {
        return new Dictionary<string, object>
        {
            { "id", reader.GetInt32(0) },
            { "sku", reader.GetString(1) },
            { "name", reader.GetString(2) },
            { "description", reader.IsDBNull(3) ? null! : reader.GetString(3) },
            { "price", reader.GetDecimal(4) },
            { "cost", reader.GetDecimal(5) },
            { "stock", reader.GetInt32(6) },
            { "tax_type", reader.GetString(7) },
            { "product_type", reader.GetString(8) },
            { "is_active", reader.GetBoolean(9) },
            { "warehouse_id", reader.IsDBNull(10) ? null! : reader.GetInt32(10) },
            { "warehouse_name", reader.IsDBNull(11) ? null! : reader.GetString(11) },
            { "created_at", reader.GetDateTime(12) }
        };
    }
}

public class ImportProductRow
{
    public int row_number { get; set; }
    public string sku { get; set; } = "";
    public string name { get; set; } = "";
    public string? description { get; set; }
    public decimal price { get; set; }
    public decimal cost { get; set; }
    public int stock { get; set; }
    public string tax_type { get; set; } = "standard";
    public string product_type { get; set; } = "product";
    public string? warehouse_name { get; set; }
    public List<string> errors { get; set; } = new();
}