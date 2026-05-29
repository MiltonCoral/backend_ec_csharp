using Npgsql;

public static class Db
{
    private static readonly string ConnectionString =
        Environment.GetEnvironmentVariable("DATABASE_URL")
        ?? throw new InvalidOperationException(
            "Variable DATABASE_URL no configurada"
        );

    public static NpgsqlConnection GetConnection()
    {
        var conn = new NpgsqlConnection(ConnectionString);
        conn.Open();

        return conn;
    }
}