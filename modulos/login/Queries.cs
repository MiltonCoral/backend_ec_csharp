using Npgsql;

public static class LoginQueries
{
    public static Dictionary<string, object>? ObtenerUsuarioPorEmail(NpgsqlConnection conn, string email)
    {
        using var cmd = new NpgsqlCommand(
            @"SELECT u.id, u.password_hash, u.role, u.is_active, u.company_id 
              FROM users u WHERE u.email = @email;", conn);
        cmd.Parameters.AddWithValue("email", email);

        using var reader = cmd.ExecuteReader();
        if (reader.Read())
        {
            return new Dictionary<string, object>
            {
                { "id", reader.GetInt32(0) },
                { "password_hash", reader.GetString(1) },
                { "role", reader.GetString(2) },
                { "is_active", reader.GetBoolean(3) },
                { "company_id", reader.GetInt32(4) }
            };
        }
        return null;
    }
}
