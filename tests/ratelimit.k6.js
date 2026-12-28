// Checks: does a rate limit (HTTP 429) apply under overload? ONLY against local/your own test servers.
// Usage: k6 run -e URL=http://localhost:3000/api/login ratelimit.k6.js
import http from 'k6/http';
import { check } from 'k6';
export const options = { vus: 20, duration: '5s', rps: 200, thresholds: { 'checks{type:limited}': ['rate>0'] } };
export default function () {
  const r = http.post(__ENV.URL, '{}', { headers: { 'Content-Type': 'application/json' } });
  check(r, { 'limit applies (429)': (x) => x.status === 429 }, { type: 'limited' });
}
