using Npgsql;

public static class AuditQueries
{
    public static void LogAction(
        NpgsqlConnection conn,
        int? companyId,
        int? userId,
        string action,
        string objectType,
        int? objectId = null,
        string? detailJson = null)
    {
        const string sql = @"
            INSERT INTO audit_log (company_id, user_id, action, object_type, object_id, detail)
            VALUES (@cid, @uid, @action, @objType, @objId, @detail::jsonb);";

        using var cmd = new NpgsqlCommand(sql, conn);
        cmd.Parameters.AddWithValue("cid", companyId ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("uid", userId ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("action", action);
        cmd.Parameters.AddWithValue("objType", objectType);
        cmd.Parameters.AddWithValue("objId", objectId ?? (object)DBNull.Value);
        cmd.Parameters.AddWithValue("detail", detailJson ?? (object)DBNull.Value);
        cmd.ExecuteNonQuery();
    }
}