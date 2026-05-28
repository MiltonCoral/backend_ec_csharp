using Npgsql;

public static class RegistroQueries
{
    public static Dictionary<string, int> InsertarEmpresaYUsuario(
        NpgsqlConnection conn, NpgsqlTransaction tx,
        string companyName, string ruc, string razonSocial,
        string country, string plan, decimal taxRate,
        string address, string phone,
        string ownerName, string ownerEmail, string hashedPassword)
    {
        // 1. Insertar Empresa (completa según domain model)
        const string sqlEmpresa = @"
            INSERT INTO companies 
                (name, ruc, razon_social_sri, country, plan, tax_rate, address, phone, is_active, onboarding_completed_at)
            VALUES 
                (@name, @ruc, @razon, @country, @plan, @taxRate, @address, @phone, TRUE, NULL)
            RETURNING id;";

        int companyId;
        using (var cmd = new NpgsqlCommand(sqlEmpresa, conn, tx))
        {
            cmd.Parameters.AddWithValue("name", companyName);
            cmd.Parameters.AddWithValue("ruc", ruc);
            cmd.Parameters.AddWithValue("razon", razonSocial);
            cmd.Parameters.AddWithValue("country", country);
            cmd.Parameters.AddWithValue("plan", plan);
            cmd.Parameters.AddWithValue("taxRate", taxRate);
            cmd.Parameters.AddWithValue("address", address);
            cmd.Parameters.AddWithValue("phone", phone);
            companyId = (int)cmd.ExecuteScalar()!;
        }

        // 2. Insertar Usuario Admin
        const string sqlUsuario = @"
            INSERT INTO users (company_id, name, email, password_hash, role, is_active)
            VALUES (@cid, @name, @email, @pw, 'admin', TRUE)
            RETURNING id;";

        int userId;
        using (var cmd = new NpgsqlCommand(sqlUsuario, conn, tx))
        {
            cmd.Parameters.AddWithValue("cid", companyId);
            cmd.Parameters.AddWithValue("name", ownerName);
            cmd.Parameters.AddWithValue("email", ownerEmail);
            cmd.Parameters.AddWithValue("pw", hashedPassword);
            userId = (int)cmd.ExecuteScalar()!;
        }

        // 3. Seed Chart of Accounts (obligatorio para facturación/contabilidad)
        SeedChartOfAccounts(conn, tx, companyId);

        return new Dictionary<string, int>
        {
            { "company_id", companyId },
            { "user_id", userId }
        };
    }

    private static void SeedChartOfAccounts(NpgsqlConnection conn, NpgsqlTransaction tx, int companyId)
    {
        var cuentas = new[]
        {
            ("1.1.1", "Caja", "asset"),
            ("1.1.2", "Cuentas por Cobrar", "asset"),
            ("2.1.3", "IVA en Ventas por Pagar", "liability"),
            ("4.1.1", "Ingresos por Ventas", "revenue"),
            ("5.1.1", "Costo de Ventas", "expense")
        };

        const string sql = @"
            INSERT INTO accounts (company_id, code, name, account_type)
            VALUES (@cid, @code, @name, @type);";

        foreach (var (code, name, type) in cuentas)
        {
            using var cmd = new NpgsqlCommand(sql, conn, tx);
            cmd.Parameters.AddWithValue("cid", companyId);
            cmd.Parameters.AddWithValue("code", code);
            cmd.Parameters.AddWithValue("name", name);
            cmd.Parameters.AddWithValue("type", type);
            cmd.ExecuteNonQuery();
        }
    }

    public static bool ExisteEmail(NpgsqlConnection conn, string email)
    {
        using var cmd = new NpgsqlCommand(
            "SELECT COUNT(1) FROM users WHERE email = @email;", conn);
        cmd.Parameters.AddWithValue("email", email);
        return (long)cmd.ExecuteScalar()! > 0;
    }
}