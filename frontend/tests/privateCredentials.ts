import * as dotenv from 'dotenv';
import { fileURLToPath } from 'node:url';

dotenv.config({ path: fileURLToPath(new URL('../../.env.test', import.meta.url)), quiet: true });

export function credential(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`Set ${name} in the private .env.test file.`);
  return value;
}
