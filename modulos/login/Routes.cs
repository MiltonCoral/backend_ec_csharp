using Microsoft.AspNetCore.Http.Features;

public static class LoginRoutes
{
    public static void MapLoginRoutes(this WebApplication app)
    {
        app.MapPost("/api/token/", (LoginRequest req, HttpResponse response) =>
        {
            using var conn = Db.GetConnection();

            // 1. Obtener usuario
            var usuario = LoginQueries.ObtenerUsuarioPorEmail(conn, req.email);
            if (usuario == null)
                return Results.Unauthorized();

            // 2. Verificar estado
            if (!(bool)usuario["is_active"])
                return Results.Json(new { detail = "Usuario inactivo." }, statusCode: 403);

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
            response.Cookies.Append("refresh_token", refreshToken, new CookieOptions
            {
                HttpOnly = true,
                Secure = false, // Dev: false. Prod: true
                SameSite = SameSiteMode.Lax,
                MaxAge = TimeSpan.FromDays(7),
                Path = "/"
            });

            // 6. Retornar Access Token en JSON
            return Results.Ok(new
            {
                access = accessToken,
                user_id = userId,
                role = role
            });
        });
    }
}

public record LoginRequest(string email, string password);
