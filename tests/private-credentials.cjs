// Used only by manual test scripts. These values must never enter source control.
const path = require('node:path');
const dotenv = require(require.resolve('dotenv', {
  paths: [path.resolve(__dirname, '../frontend')],
}));

dotenv.config({ path: path.resolve(__dirname, '../.env.test'), quiet: true });

function credential(name) {
  const value = process.env[name];
  if (!value) throw new Error(`Set ${name} in the private .env.test file.`);
  return value;
}

module.exports = { credential };
