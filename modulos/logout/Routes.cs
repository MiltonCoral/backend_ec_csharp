public static class LogoutRoutes
{
    public static void MapLogoutRoutes(this WebApplication app)
    {
        app.MapPost("/api/logout/", (HttpContext ctx, HttpResponse response) =>
        {
            // 1. Leer la cookie de refresh token
            var refreshToken = ctx.Request.Cookies["refresh_token"];

            if (!string.IsNullOrEmpty(refreshToken))
            {
                using var conn = Db.GetConnection();

                // 2. Validar que sea un refresh token real para obtener su expiración
                var principal = AuthUtils.ValidateRefreshToken(refreshToken);
                if (principal != null)
                {
                    var handler = new System.IdentityModel.Tokens.Jwt.JwtSecurityTokenHandler();
                    var jwt = handler.ReadJwtToken(refreshToken);
                    var expiresAt = jwt.ValidTo; // UTC

                    // 3. Meterlo a la blacklist
                    LoginQueries.BlacklistToken(conn, refreshToken, expiresAt);
                }
            }

            // 4. Borrar la cookie del navegador
            response.Cookies.Delete("refresh_token", new CookieOptions
            {
                Path = "/"
            });

            return Results.Ok(new { message = "Sesión cerrada correctamente." });
        })
        .RequireAuthorization().RequireRateLimiting("user");; // Requiere JWT válido
    }
}