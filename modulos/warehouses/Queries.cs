using Npgsql;

public static class WarehouseQueries
{
    public static List<Dictionary<string, object>> Listar(NpgsqlConnection conn, int companyId)
    {
        var resultados = new List<Dictionary<string, object>>();
        using var cmd = new NpgsqlCommand(
            @"SELECT id, name, created_at FROM warehouses WHERE company_id = @cid ORDER BY name;", conn);
        cmd.Parameters.AddWithValue("cid", companyId);

        using var reader = cmd.ExecuteReader();
        while (reader.Read())
        {
            resultados.Add(new Dictionary<string, object>
            {
                { "id", reader.GetInt32(0) },
                { "name", reader.GetString(1) },
                { "created_at", reader.GetDateTime(2) }
            });
        }
        return resultados;
    }

    public static int Crear(NpgsqlConnection conn, NpgsqlTransaction tx, int companyId, string name)
    {
        const string sql = @"
            INSERT INTO warehouses (company_id, name)
            VALUES (@cid, @name)
            RETURNING id;";

        using var cmd = new NpgsqlCommand(sql, conn, tx);
        cmd.Parameters.AddWithValue("cid", companyId);
        cmd.Parameters.AddWithValue("name", name);
        return (int)cmd.ExecuteScalar()!;
    }

    public static Dictionary<string, object>? ObtenerPorId(NpgsqlConnection conn, int companyId, int id)
    {
        using var cmd = new NpgsqlCommand(
            @"SELECT id, name, created_at FROM warehouses WHERE id = @id AND company_id = @cid LIMIT 1;", conn);
        cmd.Parameters.AddWithValue("id", id);
        cmd.Parameters.AddWithValue("cid", companyId);

        using var reader = cmd.ExecuteReader();
        if (reader.Read())
        {
            return new Dictionary<string, object>
            {
                { "id", reader.GetInt32(0) },
                { "name", reader.GetString(1) },
                { "created_at", reader.GetDateTime(2) }
            };
        }
        return null;
    }

    public static bool Actualizar(NpgsqlConnection conn, int companyId, int id, string name)
    {
        const string sql = @"
            UPDATE warehouses SET name = @name WHERE id = @id AND company_id = @cid
            RETURNING id;";
        using var cmd = new NpgsqlCommand(sql, conn);
        cmd.Parameters.AddWithValue("name", name);
        cmd.Parameters.AddWithValue("id", id);
        cmd.Parameters.AddWithValue("cid", companyId);
        return cmd.ExecuteScalar() != null;
    }

    public static bool Eliminar(NpgsqlConnection conn, int companyId, int id)
    {
        // PostgreSQL ON DELETE SET NULL se encarga de productos
        const string sql = @"DELETE FROM warehouses WHERE id = @id AND company_id = @cid RETURNING id;";
        using var cmd = new NpgsqlCommand(sql, conn);
        cmd.Parameters.AddWithValue("id", id);
        cmd.Parameters.AddWithValue("cid", companyId);
        return cmd.ExecuteScalar() != null;
    }

    public static int? ObtenerIdPorNombre(NpgsqlConnection conn, int companyId, string name)
    {
        using var cmd = new NpgsqlCommand(
            @"SELECT id FROM warehouses WHERE company_id = @cid AND name = @name LIMIT 1;", conn);
        cmd.Parameters.AddWithValue("cid", companyId);
        cmd.Parameters.AddWithValue("name", name);
        var result = cmd.ExecuteScalar();
        return result == null ? null : (int)result;
    }
}