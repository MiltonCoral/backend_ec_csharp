using Npgsql;

public static class CompanyQueries
{
    public static Dictionary<string, object>? ObtenerCompaniaPorId(NpgsqlConnection conn, int companyId)
    {
        using var cmd = new NpgsqlCommand(
            @"SELECT id, name, ruc, address, phone, plan, country, tax_rate, is_active, onboarding_completed_at
              FROM companies WHERE id = @id;", conn);
        cmd.Parameters.AddWithValue("id", companyId);

        using var reader = cmd.ExecuteReader();
        if (reader.Read())
        {
            return new Dictionary<string, object>
            {
                { "id", reader.GetInt32(0) },
                { "name", reader.GetString(1) },
                { "ruc", reader.GetString(2) },
                { "address", reader.IsDBNull(3) ? "" : reader.GetString(3) },
                { "phone", reader.IsDBNull(4) ? "" : reader.GetString(4) },
                { "plan", reader.GetString(5) },
                { "country", reader.GetString(6) },
                { "tax_rate", reader.GetDecimal(7) },
                { "is_active", reader.GetBoolean(8) },
                { "onboarding_completed_at", reader.IsDBNull(9) ? null! : reader.GetDateTime(9) }
            };
        }
        return null;
    }

    public static void ActualizarCompania(
        NpgsqlConnection conn,
        int companyId,
        string name,
        string address,
        string phone)
    {
        const string sql = @"
            UPDATE companies
            SET name = @name, address = @address, phone = @phone
            WHERE id = @id;";

        using var cmd = new NpgsqlCommand(sql, conn);
        cmd.Parameters.AddWithValue("name", name);
        cmd.Parameters.AddWithValue("address", address);
        cmd.Parameters.AddWithValue("phone", phone);
        cmd.Parameters.AddWithValue("id", companyId);
        cmd.ExecuteNonQuery();
    }
}