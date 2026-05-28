using Npgsql;

public static class LoginQueries
{
    public static Dictionary<string, object>? ObtenerUsuarioPorEmail(NpgsqlConnection conn, string email)
    {
        using var cmd = new NpgsqlCommand(
            @"SELECT u.id, u.password_hash, u.role, u.is_active, u.company_id, 
                     u.name as user_name, u.email as user_email,
                     c.name as company_name, c.is_active as company_is_active, c.ruc as company_ruc
              FROM users u
              JOIN companies c ON c.id = u.company_id
              WHERE u.email = @email;", conn);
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
                { "company_id", reader.GetInt32(4) },
                { "user_name", reader.IsDBNull(5) ? null! : reader.GetString(5) },
                { "user_email", reader.IsDBNull(6) ? null! : reader.GetString(6) },
                { "company_name", reader.IsDBNull(7) ? null! : reader.GetString(7) },
                { "company_is_active", reader.GetBoolean(8) },
                { "company_ruc", reader.IsDBNull(9) ? null! : reader.GetString(9) }
            };
        }
        return null;
    }

    public static bool IsTokenBlacklisted(NpgsqlConnection conn, string token)
    {
        using var cmd = new NpgsqlCommand(
            "SELECT COUNT(1) FROM refresh_token_blacklist WHERE token = @token;", conn);
        cmd.Parameters.AddWithValue("token", token);
        return (long)cmd.ExecuteScalar()! > 0;
    }

    public static void BlacklistToken(NpgsqlConnection conn, string token, DateTime expiresAt)
    {
        using var cmd = new NpgsqlCommand(
            "INSERT INTO refresh_token_blacklist (token, expires_at) VALUES (@token, @expires_at);", conn);
        cmd.Parameters.AddWithValue("token", token);
        cmd.Parameters.AddWithValue("expires_at", expiresAt);
        cmd.ExecuteNonQuery();
    }
}