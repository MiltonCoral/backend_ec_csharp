using Npgsql;

public static class RegistroQueries
{
    public static Dictionary<string, int> InsertarEmpresaYUsuario(
        NpgsqlConnection conn, NpgsqlTransaction tx, 
        string companyName, string ruc, string razonSocial, 
        string ownerName, string ownerEmail, string hashedPassword)
    {
        int companyId;
        int userId;

        // 1. Insertar Empresa
        using (var cmdEmpresa = new NpgsqlCommand(
            "INSERT INTO companies (name, ruc, razon_social_sri, is_active) VALUES (@name, @ruc, @razon, TRUE) RETURNING id;", conn, tx))
        {
            cmdEmpresa.Parameters.AddWithValue("name", companyName);
            cmdEmpresa.Parameters.AddWithValue("ruc", ruc);
            cmdEmpresa.Parameters.AddWithValue("razon", razonSocial);
            companyId = (int)cmdEmpresa.ExecuteScalar()!;
        }

        // 2. Insertar Usuario
        using (var cmdUsuario = new NpgsqlCommand(
            "INSERT INTO users (company_id, name, email, password_hash, role, is_active) VALUES (@cid, @name, @email, @pw, 'admin', TRUE) RETURNING id;", conn, tx))
        {
            cmdUsuario.Parameters.AddWithValue("cid", companyId);
            cmdUsuario.Parameters.AddWithValue("name", ownerName);
            cmdUsuario.Parameters.AddWithValue("email", ownerEmail);
            cmdUsuario.Parameters.AddWithValue("pw", hashedPassword);
            userId = (int)cmdUsuario.ExecuteScalar()!;
        }

        return new Dictionary<string, int> { { "company_id", companyId }, { "user_id", userId } };
    }

    public static bool ExisteEmail(NpgsqlConnection conn, string email)
    {
        using var cmd = new NpgsqlCommand("SELECT COUNT(1) FROM users WHERE email = @email;", conn);
        cmd.Parameters.AddWithValue("email", email);
        return (long)cmd.ExecuteScalar()! > 0;
    }
}
