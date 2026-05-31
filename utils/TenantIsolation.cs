using System.Security.Claims;
using Npgsql;

public static class TenantIsolation
{
    // ─────────────────────────────────────────────
    // Extraer usuario autenticado del HttpContext
    // ─────────────────────────────────────────────
    public static (int userId, int companyId, string role) GetCurrentUser(HttpContext ctx)
    {
        var identity = ctx.User.Identity as ClaimsIdentity;
        if (identity == null || !identity.IsAuthenticated)
            throw new InvalidOperationException("Usuario no autenticado.");

        var userId = int.Parse(identity.FindFirst("user_id")!.Value);
        var companyId = int.Parse(identity.FindFirst("company_id")!.Value);
        var role = identity.FindFirst("role")!.Value;

        return (userId, companyId, role);
    }

    // ─────────────────────────────────────────────
    // Verificar que un recurso exista y pertenezca
    // a la compañía del usuario. Devuelve TRUE si
    // el recurso existe y es del tenant correcto.
    // ─────────────────────────────────────────────
    public static bool ResourceBelongsToCompany(
        NpgsqlConnection conn,
        string tableName,
        int resourceId,
        int companyId)
    {
        // NOTA: tableName debe venir hardcodeado en el código,
        // nunca desde el usuario, para evitar SQL injection.
        var sql = $"SELECT 1 FROM {tableName} WHERE id = @id AND company_id = @cid LIMIT 1;";
        using var cmd = new NpgsqlCommand(sql, conn);
        cmd.Parameters.AddWithValue("id", resourceId);
        cmd.Parameters.AddWithValue("cid", companyId);
        return cmd.ExecuteScalar() != null;
    }

    // ─────────────────────────────────────────────
    // Verificar rol admin. Úsalo antes de endpoints
    // que solo el admin puede usar.
    // ─────────────────────────────────────────────
    public static void RequireAdmin(string role)
    {
        if (role != "admin")
            throw new UnauthorizedAccessException("Se requiere rol de administrador.");
    }
}