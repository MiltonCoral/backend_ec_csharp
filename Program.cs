// ─── Importaciones necesarias ───────────────────────────────────────────────
// Sistema de rate limiting de ASP.NET Core
using System.Threading.RateLimiting;
using Microsoft.AspNetCore.RateLimiting;

// ─── Cargar variables de entorno desde el archivo .env ──────────────────────
// DotNetEnv lee el archivo .env y carga las variables al entorno del proceso
DotNetEnv.Env.Load();

// ─── Crear el builder de la aplicación ──────────────────────────────────────
// WebApplication.CreateBuilder configura el host, logging, configuración, etc.
var builder = WebApplication.CreateBuilder(args);

// ─── Leer la clave secreta para JWT ─────────────────────────────────────────
// Intentamos obtener la variable de entorno JWT_SECRET_KEY
string? jwtKeyNullable = Environment.GetEnvironmentVariable("JWT_SECRET_KEY");

// Si no existe la variable, lanzamos un error descriptivo para que el desarrollador
// sepa exactamente qué falta antes de continuar
if (jwtKeyNullable == null)
{
    throw new InvalidOperationException("Variable JWT_SECRET_KEY no configurada");
}

// Una vez validado, trabajamos con la versión no-nullable
string jwtKey = jwtKeyNullable;

// ─── Configurar Autenticación con JWT Bearer ─────────────────────────────────
// Registramos el esquema de autenticación "Bearer" (el estándar para tokens JWT)
builder.Services.AddAuthentication("Bearer")
    .AddJwtBearer(options =>
    {
        // TokenValidationParameters define las reglas para validar los tokens recibidos
        options.TokenValidationParameters = new Microsoft.IdentityModel.Tokens.TokenValidationParameters
        {
            // No verificamos quién emitió el token (Issuer)
            ValidateIssuer = false,

            // No verificamos para quién fue emitido el token (Audience)
            ValidateAudience = false,

            // Sí verificamos que el token no haya expirado
            ValidateLifetime = true,

            // Sí verificamos que la firma del token sea válida con nuestra clave
            ValidateIssuerSigningKey = true,

            // Convertimos el string de la clave secreta a bytes para usarla como clave simétrica
            IssuerSigningKey = new Microsoft.IdentityModel.Tokens.SymmetricSecurityKey(
                System.Text.Encoding.UTF8.GetBytes(jwtKey)
            )
        };
    });

// Registramos el servicio de Autorización (permisos y políticas)
builder.Services.AddAuthorization();

// ─── Configurar Rate Limiting ────────────────────────────────────────────────
// Rate Limiting limita cuántas solicitudes puede hacer un cliente en un período de tiempo
// Esto protege la API contra abuso, ataques de fuerza bruta, y sobrecarga
builder.Services.AddRateLimiter(options =>
{
    // Política "auth": para los endpoints de autenticación (login, registro)
    // Ventana fija: se permite un número fijo de requests por ventana de tiempo
    options.AddFixedWindowLimiter("auth", opt =>
    {
        // Máximo 10 solicitudes por ventana
        opt.PermitLimit = 10;

        // La ventana de tiempo es de 1 minuto
        opt.Window = TimeSpan.FromMinutes(1);

        // Si hay solicitudes en cola, procesar primero las más antiguas (FIFO)
        opt.QueueProcessingOrder = QueueProcessingOrder.OldestFirst;

        // No permitimos que las solicitudes rechazadas esperen en cola
        opt.QueueLimit = 0;
    });

    // Política "validate_ruc": para el endpoint de validación de RUC
    // Se permite más tráfico porque es una operación de consulta más ligera
    options.AddFixedWindowLimiter("validate_ruc", opt =>
    {
        // Máximo 60 solicitudes por ventana
        opt.PermitLimit = 60;

        // La ventana de tiempo es de 1 minuto
        opt.Window = TimeSpan.FromMinutes(1);

        // Igual que antes, procesamos en orden de llegada
        opt.QueueProcessingOrder = QueueProcessingOrder.OldestFirst;

        // Sin cola de espera
        opt.QueueLimit = 0;
    });

        // ─── NUEVO: Política "anon" ───
    // 60 peticiones/minuto para endpoints públicos sin JWT
    options.AddFixedWindowLimiter("anon", opt =>
    {
        opt.PermitLimit = 60;
        opt.Window = TimeSpan.FromMinutes(1);
        opt.QueueProcessingOrder = QueueProcessingOrder.OldestFirst;
        opt.QueueLimit = 0;
    });

    // ─── NUEVO: Política "user" ───
    // 1000 peticiones/hora para endpoints autenticados
    options.AddFixedWindowLimiter("user", opt =>
    {
        opt.PermitLimit = 1000;
        opt.Window = TimeSpan.FromHours(1);
        opt.QueueProcessingOrder = QueueProcessingOrder.OldestFirst;
        opt.QueueLimit = 0;
    });

    // Manejador para cuando se rechaza una solicitud por exceder el límite
    options.OnRejected = (ctx, ct) =>
    {
        // Respondemos con código HTTP 429 = Too Many Requests
        ctx.HttpContext.Response.StatusCode = StatusCodes.Status429TooManyRequests;

        // ValueTask.CompletedTask indica que no hay trabajo asíncrono pendiente
        return ValueTask.CompletedTask;
    };
});

// ─── Configurar CORS (Cross-Origin Resource Sharing) ─────────────────────────
// CORS controla qué dominios externos pueden hacer solicitudes a esta API
// Sin esto, el navegador bloquearía las peticiones del frontend
builder.Services.AddCors(options =>
{
    // Leemos los orígenes permitidos desde la configuración (appsettings.json o variables de entorno)
    // El valor es una cadena separada por comas, por ejemplo: "http://localhost:3000,https://mifrontend.com"
    string allowedOriginsRaw = builder.Configuration["CORS_ALLOWED_ORIGINS"]!;
    string[] allowedOrigins = allowedOriginsRaw.Split(',');

    // Creamos la política llamada "Frontend"
    options.AddPolicy("Frontend", policy =>
    {
        policy
            // Solo estos dominios pueden hacer peticiones
            .WithOrigins(allowedOrigins)

            // Permitimos cookies y credenciales en las solicitudes cross-origin
            .AllowCredentials()

            // Aceptamos cualquier cabecera HTTP (Authorization, Content-Type, etc.)
            .AllowAnyHeader()

            // Aceptamos cualquier método HTTP (GET, POST, PUT, DELETE, etc.)
            .AllowAnyMethod();
    });
});

// ─── Construir la aplicación ─────────────────────────────────────────────────
// Una vez registrados todos los servicios, construimos la app
var app = builder.Build();

// ─── Pipeline de Middleware ───────────────────────────────────────────────────
// El orden importa: cada solicitud pasa por estos middlewares en secuencia

// 1. CORS: aplicar la política de orígenes permitidos a todas las solicitudes
app.UseCors("Frontend");

// 2. Autenticación: leer y validar el token JWT de la solicitud (si existe)
app.UseAuthentication();

// 3. Autorización: verificar si el usuario autenticado tiene permisos para el recurso
app.UseAuthorization();

// 4. Rate Limiter: contar y limitar solicitudes ANTES de llegar a los endpoints
//    (debe ir antes de MapXxx para interceptar las solicitudes a tiempo)
app.UseRateLimiter();

// ─── Mapear rutas / Endpoints ────────────────────────────────────────────────
// Cada método Map registra los endpoints definidos en extension methods separados
app.MapValidacionEcRoutes();  // Rutas para validación de datos ecuatorianos (ej: RUC, cédula)
app.MapRegistroRoutes();      // Rutas para registro de usuarios
app.MapLoginRoutes();         // Rutas para autenticación / login


// ─── FASE 1: Nuevos módulos ───
app.MapLogoutRoutes();        
app.MapCompanyRoutes();       
app.MapTeamRoutes();         
app.MapAcceptInviteRoutes(); 

//FASE 2 
app.MapClientRoutes(); 
app.MapWarehouseRoutes();
app.MapProductRoutes();

// ─── Iniciar la aplicación ───────────────────────────────────────────────────
app.Run();