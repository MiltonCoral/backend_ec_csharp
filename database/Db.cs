using Npgsql;

public static class Db
{
    // En producción esto viene de appsettings.json o variables de entorno
    private static readonly string ConnectionString = "Host=localhost;Port=5432;Username=postgres;Password=miltonxd123;Database=backend-ec";

    public static NpgsqlConnection GetConnection()
    {
        var conn = new NpgsqlConnection(ConnectionString);
        conn.Open();
        return conn;
    }
}
