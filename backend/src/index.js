import express from 'express';
import cors from 'cors';
import helmet from 'helmet';
import rateLimit from 'express-rate-limit';
import dotenv from 'dotenv';

import playersRouter from './routes/players.js';
import predictionsRouter from './routes/predictions.js';
import prizePicksRouter from './routes/prizepicks.js';
import trackerRouter from './routes/tracker.js';
import settingsRouter from './routes/settings.js';
import healthRouter from './routes/health.js';
import gamesRouter from './routes/games.js';
import { runMigrations } from './migrate.js';

dotenv.config();

const app = express();

app.use(helmet());
const allowedOrigins = process.env.FRONTEND_URL
  ? process.env.FRONTEND_URL.split(',')
  : ['http://localhost:5173'];
app.use(cors({
  origin: (origin, cb) => {
    // Allow requests with no origin (curl, Render health checks) and whitelisted origins
    if (!origin || allowedOrigins.some(o => origin.startsWith(o))) return cb(null, true);
    cb(new Error(`CORS: origin ${origin} not allowed`));
  },
  credentials: true,
}));
app.use(express.json());

const limiter = rateLimit({ windowMs: 15 * 60 * 1000, max: 200 });
app.use(limiter);

app.use('/api/players', playersRouter);
app.use('/api/predictions', predictionsRouter);
app.use('/api/prizepicks', prizePicksRouter);
app.use('/api/tracker', trackerRouter);
app.use('/api/settings', settingsRouter);
app.use('/api/games', gamesRouter);
app.use('/api/health', healthRouter);

app.use((err, req, res, next) => {
  console.error(err.stack);
  res.status(500).json({ error: 'Internal server error', message: err.message });
});

const PORT = process.env.PORT || 3001;

// Run migrations before accepting traffic
runMigrations()
  .then(() => {
    app.listen(PORT, () => console.log(`Backend running on :${PORT}`));
  })
  .catch(err => {
    console.error('Startup failed during migration:', err);
    process.exit(1);
  });
