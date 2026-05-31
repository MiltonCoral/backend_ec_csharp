using Npgsql;

public static class AcceptInviteQueries
{
    public static int CrearUsuarioDesdeInvitacion(
        NpgsqlConnection conn, NpgsqlTransaction tx,
        int companyId, string name, string email, string hashedPassword, string role)
    {
        const string sql = @"
            INSERT INTO users (company_id, name, email, password_hash, role, is_active)
            VALUES (@cid, @name, @email, @pw, @role, TRUE)
            RETURNING id;";

        using var cmd = new NpgsqlCommand(sql, conn, tx);
        cmd.Parameters.AddWithValue("cid", companyId);
        cmd.Parameters.AddWithValue("name", name);
        cmd.Parameters.AddWithValue("email", email);
        cmd.Parameters.AddWithValue("pw", hashedPassword);
        cmd.Parameters.AddWithValue("role", role);
        return (int)cmd.ExecuteScalar()!;
    }
}