using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text;
using Microsoft.IdentityModel.Tokens;

public static class AuthUtils
{
    private static readonly string SecretKey =
        Environment.GetEnvironmentVariable("JWT_SECRET_KEY")
        ?? throw new InvalidOperationException(
            "Variable JWT_SECRET_KEY no configurada"
        );

    private static readonly SymmetricSecurityKey Key =
        new SymmetricSecurityKey(Encoding.UTF8.GetBytes(SecretKey));

    // ─────────────────────────────────────────────
    // Password Hashing
    // ─────────────────────────────────────────────

    public static string HashPassword(string plainPassword)
    {
        return BCrypt.Net.BCrypt.HashPassword(plainPassword);
    }

    public static bool VerifyPassword(
        string plainPassword,
        string hashedPassword
    )
    {
        return BCrypt.Net.BCrypt.Verify(
            plainPassword,
            hashedPassword
        );
    }

    // ─────────────────────────────────────────────
    // Access Token
    // ─────────────────────────────────────────────

    public static string CreateAccessToken(
        int userId,
        int companyId,
        string role
    )
    {
        var claims = new List<Claim>
        {
            new Claim("user_id", userId.ToString()),
            new Claim("company_id", companyId.ToString()),
            new Claim("role", role),
            new Claim("type", "access")
        };

        var credentials = new SigningCredentials(
            Key,
            SecurityAlgorithms.HmacSha256
        );

        var token = new JwtSecurityToken(
            claims: claims,
            expires: DateTime.UtcNow.AddMinutes(15),
            signingCredentials: credentials
        );

        return new JwtSecurityTokenHandler()
            .WriteToken(token);
    }

    // ─────────────────────────────────────────────
    // Refresh Token
    // ─────────────────────────────────────────────

    public static string CreateRefreshToken(
        int userId,
        int companyId,
        string role
    )
    {
        var claims = new List<Claim>
        {
            new Claim("user_id", userId.ToString()),
            new Claim("company_id", companyId.ToString()),
            new Claim("role", role),
            new Claim("type", "refresh")
        };

        var credentials = new SigningCredentials(
            Key,
            SecurityAlgorithms.HmacSha256
        );

        var token = new JwtSecurityToken(
            claims: claims,
            expires: DateTime.UtcNow.AddDays(7),
            signingCredentials: credentials
        );

        return new JwtSecurityTokenHandler()
            .WriteToken(token);
    }

    // ─────────────────────────────────────────────
    // Validar Refresh Token
    // ─────────────────────────────────────────────

    public static ClaimsPrincipal? ValidateRefreshToken(string token)
    {
        var tokenHandler = new JwtSecurityTokenHandler();

        tokenHandler.InboundClaimTypeMap.Clear();

        var validationParameters = new TokenValidationParameters
        {
            ValidateIssuer = false,
            ValidateAudience = false,
            ValidateLifetime = true,
            ValidateIssuerSigningKey = true,
            IssuerSigningKey = Key,
            ClockSkew = TimeSpan.Zero
        };

        try
        {
            var principal = tokenHandler.ValidateToken(
                token,
                validationParameters,
                out var validatedToken
            );

            // Validar algoritmo
            if (validatedToken is not JwtSecurityToken jwtToken)
                return null;

            if (!jwtToken.Header.Alg.Equals(
                    SecurityAlgorithms.HmacSha256,
                    StringComparison.OrdinalIgnoreCase))
            {
                return null;
            }

            // Verificar que sea refresh token
            var typeClaim = principal.FindFirst("type")?.Value;

            if (typeClaim != "refresh")
                return null;

            return principal;
        }
        catch
        {
            return null;
        }
    }

    // ─────────────────────────────────────────────
    // Validar Access Token
    // ─────────────────────────────────────────────

    public static ClaimsPrincipal? ValidateAccessToken(string token)
    {
        var tokenHandler = new JwtSecurityTokenHandler();

        tokenHandler.InboundClaimTypeMap.Clear();

        var validationParameters = new TokenValidationParameters
        {
            ValidateIssuer = false,
            ValidateAudience = false,
            ValidateLifetime = true,
            ValidateIssuerSigningKey = true,
            IssuerSigningKey = Key,
            ClockSkew = TimeSpan.Zero
        };

        try
        {
            var principal = tokenHandler.ValidateToken(
                token,
                validationParameters,
                out var validatedToken
            );

            if (validatedToken is not JwtSecurityToken jwtToken)
                return null;

            if (!jwtToken.Header.Alg.Equals(
                    SecurityAlgorithms.HmacSha256,
                    StringComparison.OrdinalIgnoreCase))
            {
                return null;
            }

            var typeClaim = principal.FindFirst("type")?.Value;

            if (typeClaim != "access")
                return null;

            return principal;
        }
        catch
        {
            return null;
        }
    }
}