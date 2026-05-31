using Npgsql;

public static class ClientQueries
{
    public static List<Dictionary<string, object>> ListarClientes(NpgsqlConnection conn, int companyId)
    {
        var resultados = new List<Dictionary<string, object>>();
        using var cmd = new NpgsqlCommand(
            @"SELECT id, name, identifier_number, identifier_type, email, phone, address, created_at
              FROM clients WHERE company_id = @cid ORDER BY name;", conn);
        cmd.Parameters.AddWithValue("cid", companyId);

        using var reader = cmd.ExecuteReader();
        while (reader.Read())
        {
            resultados.Add(new Dictionary<string, object>
            {
                { "id", reader.GetInt32(0) },
                { "name", reader.GetString(1) },
                { "identifier_number", reader.GetString(2) },
                { "identifier_type", reader.GetString(3) },
                { "email", reader.IsDBNull(4) ? null! : reader.GetString(4) },
                { "phone", reader.IsDBNull(5) ? null! : reader.GetString(5) },
                { "address", reader.IsDBNull(6) ? null! : reader.GetString(6) },
                { "created_at", reader.GetDateTime(7) }
            });
        }
        return resultados;
    }

    public static int CrearCliente(NpgsqlConnection conn, NpgsqlTransaction tx, int companyId,
        string name, string identifierNumber, string identifierType,
        string? email, string? phone, string? address)
    {
        const string sql = @"
            INSERT INTO clients (company_id, name, identifier_number, identifier_type, email, phone, address)
            VALUES (@cid, @name, @idnum, @idtype, @email, @phone, @address)
            RETURNING id;";

        using var cmd = new NpgsqlCommand(sql, conn, tx);
        cmd.Parameters.AddWithValue("cid", companyId);
        cmd.Parameters.AddWithValue("name", name);
        cmd.Parameters.AddWithValue("idnum", identifierNumber);
        cmd.Parameters.AddWithValue("idtype", identifierType);
        cmd.Parameters.AddWithValue("email", email ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("phone", phone ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("address", address ?? (object)DBNull.Value);
        return (int)cmd.ExecuteScalar()!;
    }

    public static Dictionary<string, object>? ObtenerClientePorId(NpgsqlConnection conn, int companyId, int clientId)
    {
        using var cmd = new NpgsqlCommand(
            @"SELECT id, name, identifier_number, identifier_type, email, phone, address, created_at
              FROM clients WHERE id = @id AND company_id = @cid LIMIT 1;", conn);
        cmd.Parameters.AddWithValue("id", clientId);
        cmd.Parameters.AddWithValue("cid", companyId);

        using var reader = cmd.ExecuteReader();
        if (reader.Read())
        {
            return new Dictionary<string, object>
            {
                { "id", reader.GetInt32(0) },
                { "name", reader.GetString(1) },
                { "identifier_number", reader.GetString(2) },
                { "identifier_type", reader.GetString(3) },
                { "email", reader.IsDBNull(4) ? null! : reader.GetString(4) },
                { "phone", reader.IsDBNull(5) ? null! : reader.GetString(5) },
                { "address", reader.IsDBNull(6) ? null! : reader.GetString(6) },
                { "created_at", reader.GetDateTime(7) }
            };
        }
        return null;
    }

    public static bool ActualizarCliente(NpgsqlConnection conn, int companyId, int clientId,
        string name, string identifierNumber, string identifierType,
        string? email, string? phone, string? address)
    {
        const string sql = @"
            UPDATE clients
            SET name = @name, identifier_number = @idnum, identifier_type = @idtype,
                email = @email, phone = @phone, address = @address, updated_at = NOW()
            WHERE id = @id AND company_id = @cid
            RETURNING id;";

        using var cmd = new NpgsqlCommand(sql, conn);
        cmd.Parameters.AddWithValue("name", name);
        cmd.Parameters.AddWithValue("idnum", identifierNumber);
        cmd.Parameters.AddWithValue("idtype", identifierType);
        cmd.Parameters.AddWithValue("email", email ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("phone", phone ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("address", address ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("id", clientId);
        cmd.Parameters.AddWithValue("cid", companyId);
        return cmd.ExecuteScalar() != null;
    }

    public static bool EliminarCliente(NpgsqlConnection conn, int companyId, int clientId)
    {
        // Verificar que no tenga facturas antes de borrar
        using var checkCmd = new NpgsqlCommand(
            "SELECT 1 FROM invoices WHERE client_id = @cid AND company_id = @co LIMIT 1;", conn);
        checkCmd.Parameters.AddWithValue("cid", clientId);
        checkCmd.Parameters.AddWithValue("co", companyId);
        if (checkCmd.ExecuteScalar() != null)
            throw new InvalidOperationException("El cliente tiene facturas asociadas.");

        using var cmd = new NpgsqlCommand(
            "DELETE FROM clients WHERE id = @id AND company_id = @cid RETURNING id;", conn);
        cmd.Parameters.AddWithValue("id", clientId);
        cmd.Parameters.AddWithValue("cid", companyId);
        return cmd.ExecuteScalar() != null;
    }
}