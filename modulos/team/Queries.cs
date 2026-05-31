using Npgsql;

public static class TeamQueries
{
    // ─── Listar miembros de la compañía ───
    public static List<Dictionary<string, object>> ListarMiembros(NpgsqlConnection conn, int companyId)
    {
        var resultados = new List<Dictionary<string, object>>();
        using var cmd = new NpgsqlCommand(
            @"SELECT id, name, email, role, is_active, created_at
              FROM users WHERE company_id = @cid ORDER BY id;", conn);
        cmd.Parameters.AddWithValue("cid", companyId);

        using var reader = cmd.ExecuteReader();
        while (reader.Read())
        {
            resultados.Add(new Dictionary<string, object>
            {
                { "id", reader.GetInt32(0) },
                { "name", reader.IsDBNull(1) ? null! : reader.GetString(1) },
                { "email", reader.GetString(2) },
                { "role", reader.GetString(3) },
                { "is_active", reader.GetBoolean(4) },
                { "created_at", reader.GetDateTime(5) }
            });
        }
        return resultados;
    }

    // ─── Insertar invitación ───
    public static void InsertarInvitacion(
        NpgsqlConnection conn, NpgsqlTransaction tx,
        int companyId, string name, string email, string role, string token, DateTime expiresAt)
    {
        const string sql = @"
            INSERT INTO invitations (company_id, email, name, role, token, expires_at)
            VALUES (@cid, @email, @name, @role, @token, @expires);";

        using var cmd = new NpgsqlCommand(sql, conn, tx);
        cmd.Parameters.AddWithValue("cid", companyId);
        cmd.Parameters.AddWithValue("email", email);
        cmd.Parameters.AddWithValue("name", name);
        cmd.Parameters.AddWithValue("role", role);
        cmd.Parameters.AddWithValue("token", token);
        cmd.Parameters.AddWithValue("expires", expiresAt);
        cmd.ExecuteNonQuery();
    }

    // ─── Buscar invitación por token ───
    public static Dictionary<string, object>? ObtenerInvitacionPorToken(NpgsqlConnection conn, string token)
    {
        using var cmd = new NpgsqlCommand(
            @"SELECT id, company_id, email, name, role, expires_at, used_at
              FROM invitations WHERE token = @token LIMIT 1;", conn);
        cmd.Parameters.AddWithValue("token", token);

        using var reader = cmd.ExecuteReader();
        if (reader.Read())
        {
            return new Dictionary<string, object>
            {
                { "id", reader.GetInt32(0) },
                { "company_id", reader.GetInt32(1) },
                { "email", reader.GetString(2) },
                { "name", reader.IsDBNull(3) ? null! : reader.GetString(3) },
                { "role", reader.GetString(4) },
                { "expires_at", reader.GetDateTime(5) },
                { "used_at", reader.IsDBNull(6) ? null! : reader.GetDateTime(6) }
            };
        }
        return null;
    }

    // ─── Marcar invitación como usada ───
    public static void MarcarInvitacionUsada(NpgsqlConnection conn, NpgsqlTransaction tx, int invitationId)
    {
        using var cmd = new NpgsqlCommand(
            "UPDATE invitations SET used_at = NOW() WHERE id = @id;", conn, tx);
        cmd.Parameters.AddWithValue("id", invitationId);
        cmd.ExecuteNonQuery();
    }

    // ─── Desactivar usuario (soft delete) ───
    public static bool DesactivarUsuario(NpgsqlConnection conn, int userId, int companyId)
    {
        using var cmd = new NpgsqlCommand(
            @"UPDATE users SET is_active = FALSE
              WHERE id = @id AND company_id = @cid
              RETURNING id;", conn);
        cmd.Parameters.AddWithValue("id", userId);
        cmd.Parameters.AddWithValue("cid", companyId);
        return cmd.ExecuteScalar() != null;
    }

    // ─── Reactivar usuario ───
    public static bool ReactivarUsuario(NpgsqlConnection conn, int userId, int companyId)
    {
        using var cmd = new NpgsqlCommand(
            @"UPDATE users SET is_active = TRUE
              WHERE id = @id AND company_id = @cid
              RETURNING id;", conn);
        cmd.Parameters.AddWithValue("id", userId);
        cmd.Parameters.AddWithValue("cid", companyId);
        return cmd.ExecuteScalar() != null;
    }

    // ─── Verificar si email ya existe en la compañía ───
    public static bool ExisteEmailEnCompania(NpgsqlConnection conn, string email, int companyId)
    {
        using var cmd = new NpgsqlCommand(
            "SELECT COUNT(1) FROM users WHERE email = @email AND company_id = @cid;", conn);
        cmd.Parameters.AddWithValue("email", email);
        cmd.Parameters.AddWithValue("cid", companyId);
        return (long)cmd.ExecuteScalar()! > 0;
    }
}