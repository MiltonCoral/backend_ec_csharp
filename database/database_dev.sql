-- ============================================================
-- SCHEMA PARA PROBAR: Login + Registro + Validación SRI
-- ============================================================

-- 1. COMPANIES
-- Usada por: Registro (INSERT), Login (JOIN para verificar estado compañía)
CREATE TABLE IF NOT EXISTS companies (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    ruc VARCHAR(13) UNIQUE NOT NULL,
    razon_social_sri VARCHAR(255),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_companies_ruc ON companies(ruc);

-- 2. USERS  
-- Usada por: Registro (INSERT admin), Login (SELECT + JOIN con companies)
CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    company_id INTEGER REFERENCES companies(id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(50) DEFAULT 'staff',
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_users_company ON users(company_id);

-- 3. REFRESH TOKEN BLACKLIST
-- Usada por: Login/Refresh (POST /api/token/refresh/) para rotación y anti-replay
CREATE TABLE IF NOT EXISTS refresh_token_blacklist (
    id SERIAL PRIMARY KEY,
    token TEXT NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    blacklisted_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_blacklist_token ON refresh_token_blacklist(token);
CREATE INDEX IF NOT EXISTS idx_blacklist_expires ON refresh_token_blacklist(expires_at);

-- 4. ACCOUNTS (Chart of Accounts)
-- Usada por: Registro (seed automático de 5 cuentas contables dentro de la transacción)
CREATE TABLE IF NOT EXISTS accounts (
    id SERIAL PRIMARY KEY,
    company_id INTEGER REFERENCES companies(id) ON DELETE CASCADE,
    code VARCHAR(50) NOT NULL,
    name VARCHAR(255) NOT NULL,
    account_type VARCHAR(50) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_company_account UNIQUE (company_id, code)
);

CREATE INDEX IF NOT EXISTS idx_accounts_company ON accounts(company_id);