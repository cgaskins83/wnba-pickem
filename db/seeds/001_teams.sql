-- WNBA Teams seed data (ESPN IDs)
INSERT INTO teams (espn_id, name, abbreviation) VALUES
  ('4', 'Atlanta Dream', 'ATL'),
  ('5', 'Chicago Sky', 'CHI'),
  ('6', 'Connecticut Sun', 'CON'),
  ('3', 'Dallas Wings', 'DAL'),
  ('8', 'Indiana Fever', 'IND'),
  ('10', 'Las Vegas Aces', 'LV'),
  ('11', 'Los Angeles Sparks', 'LA'),
  ('14', 'Minnesota Lynx', 'MIN'),
  ('16', 'New York Liberty', 'NY'),
  ('17', 'Phoenix Mercury', 'PHX'),
  ('20', 'Seattle Storm', 'SEA'),
  ('19', 'Washington Mystics', 'WSH'),
  ('24', 'Golden State Valkyries', 'GSV'),
  ('26', 'Portland Fire', 'POR')
ON CONFLICT (espn_id) DO NOTHING;
