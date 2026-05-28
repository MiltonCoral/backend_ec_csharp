using System.Security.Claims;

public static class LoginRoutes
{
    public static void MapLoginRoutes(this WebApplication app)
    {
        // ─── POST /api/token/ ───
        app.MapPost("/api/token/", (LoginRequest req, HttpResponse response, IConfiguration config) =>
        {
            using var conn = Db.GetConnection();

            // 1. Obtener usuario + compañía
            var usuario = LoginQueries.ObtenerUsuarioPorEmail(conn, req.email);
            if (usuario == null)
                return Results.Unauthorized();

            // 2. Verificar estado usuario y compañía
            if (!(bool)usuario["is_active"])
                return Results.Json(new { detail = "Usuario inactivo." }, statusCode: 403);

            if (!(bool)usuario["company_is_active"])
                return Results.Json(new { detail = "Compañía desactivada." }, statusCode: 403);

            // 3. Verificar contraseña
            var hashedPw = (string)usuario["password_hash"];
            if (!AuthUtils.VerifyPassword(req.password, hashedPw))
                return Results.Unauthorized();

            // 4. Generar Tokens
            var userId = (int)usuario["id"];
            var companyId = (int)usuario["company_id"];
            var role = (string)usuario["role"];

            var accessToken = AuthUtils.CreateAccessToken(userId, companyId, role);
            var refreshToken = AuthUtils.CreateRefreshToken(userId, companyId, role);

            // 5. Setear cookie httpOnly para el Refresh Token
            var secure = bool.TryParse(config["COOKIE_SECURE"], out var cfgSecure) && cfgSecure;
            response.Cookies.Append("refresh_token", refreshToken, new CookieOptions
            {
                HttpOnly = true,
                Secure = secure,
                SameSite = SameSiteMode.Lax,
                MaxAge = TimeSpan.FromDays(7),
                Path = "/"
            });

            // 6. Retornar Access Token + user completo
            return Results.Ok(new
            {
                access = accessToken,
                user_id = userId,
                role = role,
                user = new
                {
                    id = userId,
                    name = usuario["user_name"],
                    email = usuario["user_email"],
                    role = role,
                    company_id = companyId,
                    company = new
                    {
                        id = companyId,
                        name = usuario["company_name"],
                        ruc = usuario["company_ruc"]
                    }
                }
            });
        })
        .RequireRateLimiting("auth");

        // ─── POST /api/token/refresh/ ───
        app.MapPost("/api/token/refresh/", (HttpContext ctx, HttpResponse response, IConfiguration config) =>
        {
            var refreshToken = ctx.Request.Cookies["refresh_token"];
            if (string.IsNullOrEmpty(refreshToken))
                return Results.Unauthorized();

            using var conn = Db.GetConnection();

            // 1. Verificar blacklist
            if (LoginQueries.IsTokenBlacklisted(conn, refreshToken))
                return Results.Unauthorized();

            // 2. Validar refresh token y extraer claims
            var principal = AuthUtils.ValidateRefreshToken(refreshToken);
            if (principal == null)
                return Results.Unauthorized();

            var userId = int.Parse(principal.FindFirst("user_id")!.Value);
            var companyId = int.Parse(principal.FindFirst("company_id")!.Value);
            var role = principal.FindFirst("role")!.Value;

            // 3. Blacklist old refresh token
            var expUnix = long.Parse(principal.FindFirst("exp")!.Value);
            var expiresAt = DateTimeOffset.FromUnixTimeSeconds(expUnix).UtcDateTime;
            LoginQueries.BlacklistToken(conn, refreshToken, expiresAt);

            // 4. Generar nuevos tokens
            var newAccess = AuthUtils.CreateAccessToken(userId, companyId, role);
            var newRefresh = AuthUtils.CreateRefreshToken(userId, companyId, role);

            // 5. Rotar cookie
            var secure = bool.TryParse(config["COOKIE_SECURE"], out var cfgSecure) && cfgSecure;
            response.Cookies.Append("refresh_token", newRefresh, new CookieOptions
            {
                HttpOnly = true,
                Secure = secure,
                SameSite = SameSiteMode.Lax,
                MaxAge = TimeSpan.FromDays(7),
                Path = "/"
            });

            // 6. Retornar nuevo access + user
            return Results.Ok(new
            {
                access = newAccess,
                user = new
                {
                    id = userId,
                    role = role,
                    company_id = companyId
                }
            });
        })
        .RequireRateLimiting("auth");
    }
}

public record LoginRequest(string email, string password);