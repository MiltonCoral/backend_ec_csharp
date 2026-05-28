using Npgsql;

public static class Db
{
    // En producción esto viene de appsettings.json o variables de entorno
    private static readonly string ConnectionString = "Host=localhost;Username=postgres;Password=secret;Database=erp_dev";

    public static NpgsqlConnection GetConnection()
    {
        var conn = new NpgsqlConnection(ConnectionString);
        conn.Open();
        return conn;
    }
}
