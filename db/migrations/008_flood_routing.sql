-- Project default requested for flood-related coordination. Validate local jurisdiction
-- before production; preserve any existing operator-configured mapping.
INSERT INTO category_map (category, department_code) VALUES ('flooding', 'WATER')
ON CONFLICT (category) DO NOTHING;
