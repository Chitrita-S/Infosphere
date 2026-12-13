-- ============================================================
-- Manufacturing Tool Crib Management System - Database Schema
-- Run once:   mysql -u root -p < schema.sql
-- Then create the admin login with:   python create_admin.py
-- ============================================================

CREATE DATABASE IF NOT EXISTS toolcrib_system;
USE toolcrib_system;

-- ---------------- DEPARTMENTS ----------------
CREATE TABLE IF NOT EXISTS departments (
    id      INT AUTO_INCREMENT PRIMARY KEY,
    name    VARCHAR(100) NOT NULL UNIQUE
);

-- ---------------- USERS (admin = crib manager, employee = factory staff) ----------------
CREATE TABLE IF NOT EXISTS users (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    full_name       VARCHAR(120) NOT NULL,
    email           VARCHAR(150) NOT NULL UNIQUE,
    username        VARCHAR(80)  NOT NULL UNIQUE,
    password_hash   VARCHAR(255) NOT NULL,
    role            ENUM('admin', 'employee') NOT NULL DEFAULT 'employee',
    emp_code        VARCHAR(50)  DEFAULT NULL UNIQUE,
    department_id   INT          DEFAULT NULL,
    designation     VARCHAR(100) DEFAULT NULL,
    phone           VARCHAR(20)  DEFAULT NULL,
    created_at      TIMESTAMP    DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (department_id) REFERENCES departments(id) ON DELETE SET NULL
);

-- ---------------- TOOLS (each physical tool = one row with its own QR code) ----------------
CREATE TABLE IF NOT EXISTS tools (
    id                        INT AUTO_INCREMENT PRIMARY KEY,
    name                      VARCHAR(150) NOT NULL,
    category                  VARCHAR(80)  DEFAULT 'General',
    brand                     VARCHAR(80)  DEFAULT NULL,
    model                     VARCHAR(80)  DEFAULT NULL,
    serial_no                 VARCHAR(80)  DEFAULT NULL,
    qr_code                   VARCHAR(50)  NOT NULL UNIQUE,      -- text encoded in the printed QR label
    location                  VARCHAR(80)  DEFAULT NULL,         -- rack / bin in the crib
    status                    ENUM('available', 'issued', 'damaged', 'maintenance') NOT NULL DEFAULT 'available',
    purchase_date             DATE DEFAULT NULL,
    maintenance_interval_days INT NOT NULL DEFAULT 0,            -- 0 = no scheduled maintenance
    last_maintained_on        DATE DEFAULT NULL,
    next_maintenance_due      DATE DEFAULT NULL,
    maintenance_reminder_on   DATE DEFAULT NULL,                 -- last day a reminder email was sent
    added_on                  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ---------------- TOOL REQUESTS (employee asks, admin approves / rejects) ----------------
CREATE TABLE IF NOT EXISTS tool_requests (
    id               INT AUTO_INCREMENT PRIMARY KEY,
    user_id          INT NOT NULL,
    tool_id          INT NOT NULL,
    purpose          VARCHAR(255) NOT NULL,
    expected_return  DATETIME NOT NULL,
    status           ENUM('pending', 'approved', 'rejected', 'cancelled', 'issued') NOT NULL DEFAULT 'pending',
    admin_remarks    VARCHAR(255) DEFAULT NULL,
    requested_on     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    decided_on       DATETIME DEFAULT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (tool_id) REFERENCES tools(id) ON DELETE CASCADE
);

-- ---------------- TOOL ISSUES (issue + return log) ----------------
CREATE TABLE IF NOT EXISTS tool_issues (
    id                   INT AUTO_INCREMENT PRIMARY KEY,
    tool_id              INT NOT NULL,
    user_id              INT NOT NULL,
    request_id           INT DEFAULT NULL,
    issued_on            DATETIME NOT NULL,
    expected_return      DATETIME NOT NULL,
    returned_on          DATETIME DEFAULT NULL,
    status               ENUM('issued', 'returned') NOT NULL DEFAULT 'issued',
    return_condition     ENUM('good', 'damaged', 'needs_maintenance') DEFAULT NULL,
    return_notes         VARCHAR(255) DEFAULT NULL,
    overdue_notified_on  DATE DEFAULT NULL,
    FOREIGN KEY (tool_id) REFERENCES tools(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (request_id) REFERENCES tool_requests(id) ON DELETE SET NULL
);

-- ---------------- MAINTENANCE RECORDS ----------------
CREATE TABLE IF NOT EXISTS maintenance_records (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    tool_id       INT NOT NULL,
    record_type   ENUM('damage', 'preventive', 'repair') NOT NULL DEFAULT 'preventive',
    description   VARCHAR(255) NOT NULL,
    reported_by   INT DEFAULT NULL,
    reported_on   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    due_date      DATE DEFAULT NULL,
    status        ENUM('open', 'in_progress', 'completed') NOT NULL DEFAULT 'open',
    completed_on  DATE DEFAULT NULL,
    cost          DECIMAL(10,2) DEFAULT NULL,
    FOREIGN KEY (tool_id) REFERENCES tools(id) ON DELETE CASCADE,
    FOREIGN KEY (reported_by) REFERENCES users(id) ON DELETE SET NULL
);

-- ---------------- SEED DATA ----------------
INSERT IGNORE INTO departments (name) VALUES
('Production'), ('Maintenance'), ('Quality Control'), ('CNC Machining'), ('Assembly'), ('Fabrication & Welding');

INSERT IGNORE INTO tools (name, category, brand, model, serial_no, qr_code, location, purchase_date, maintenance_interval_days, last_maintained_on, next_maintenance_due) VALUES
('Torque Wrench 10-100 Nm',      'Hand Tools',  'Stanley',  'STMT73588',     'SN-TW-1001', 'TL-0001', 'Rack A1',     '2024-02-10', 90,  CURDATE(), DATE_ADD(CURDATE(), INTERVAL 2 DAY)),
('Digital Vernier Caliper 150mm','Measuring',   'Mitutoyo', '500-196-30',    'SN-VC-2001', 'TL-0002', 'Rack B1',     '2024-03-05', 180, CURDATE(), DATE_ADD(CURDATE(), INTERVAL 60 DAY)),
('Outside Micrometer 0-25mm',    'Measuring',   'Mitutoyo', '103-137',       'SN-MC-2002', 'TL-0003', 'Rack B1',     '2024-03-05', 180, CURDATE(), DATE_ADD(CURDATE(), INTERVAL 75 DAY)),
('Cordless Drill 18V',           'Power Tools', 'Bosch',    'GSR 18V-55',    'SN-DR-3001', 'TL-0004', 'Rack C2',     '2023-11-20', 120, CURDATE(), DATE_ADD(CURDATE(), INTERVAL 45 DAY)),
('Angle Grinder 4 inch',         'Power Tools', 'Makita',   '9553NB',        'SN-AG-3002', 'TL-0005', 'Rack C2',     '2023-12-01', 120, CURDATE(), DATE_ADD(CURDATE(), INTERVAL 30 DAY)),
('Digital Multimeter',           'Electrical',  'Fluke',    '117',           'SN-MM-4001', 'TL-0006', 'Rack D1',     '2024-01-15', 365, CURDATE(), DATE_ADD(CURDATE(), INTERVAL 200 DAY)),
('CNC Tool Holder ER32',         'CNC Tooling', 'Sandvik',  'ER32-100',      'SN-TH-5001', 'TL-0007', 'Rack E3',     '2024-05-02', 0,   NULL,      NULL),
('Hydraulic Bottle Jack 5T',     'Lifting',     'Jackson',  'HJ-5T',         'SN-HJ-6001', 'TL-0008', 'Floor Bay 2', '2023-08-18', 180, CURDATE(), DATE_ADD(CURDATE(), INTERVAL 90 DAY)),
('MIG Welding Machine 250A',     'Welding',     'Lincoln',  'Power MIG 256', 'SN-WM-7001', 'TL-0009', 'Weld Bay',    '2023-06-10', 90,  CURDATE(), DATE_ADD(CURDATE(), INTERVAL 20 DAY)),
('Bench Vise 6 inch',            'Hand Tools',  'Wilton',   'WVB-6',         'SN-BV-1002', 'TL-0010', 'Rack A3',     '2022-09-09', 0,   NULL,      NULL);

-- NOTE: The admin (tool crib manager) account is created with:  python create_admin.py
