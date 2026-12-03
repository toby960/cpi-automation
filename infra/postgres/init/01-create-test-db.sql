-- Runs once when the Compose volume is first initialized.
-- A separate database for automated tests so they never touch development data.
CREATE DATABASE construction_ops_test;
