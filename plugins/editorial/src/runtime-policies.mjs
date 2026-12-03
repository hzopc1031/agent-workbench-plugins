import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFileSync } from 'node:fs';

const stateDir = fileURLToPath(new URL('../.local/', import.meta.url));

function statePath(value) {
  if (typeof value !== 'string' || !value || path.isAbsolute(value))
    throw Error('栏目配置路径必须相对于 .local。');
  const full = path.resolve(stateDir, value);
  const relative = path.relative(stateDir, full);
  if (!relative || relative === '..' || relative.startsWith('..' + path.sep) || path.isAbsolute(relative))
    throw Error('栏目配置路径超出 .local。');
  return full;
}

export function loadRuntimePolicies() {
  const file = path.join(stateDir, 'policies.json');
  let source;
  try {
    source = JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
    return {};
  }
  return Object.fromEntries(Object.entries(source).map(([id, policy]) => [id, {
    ...policy,
    jobs: statePath(policy.jobs),
    activationFile: statePath(policy.activationFile),
    checkFiles: policy.checkFiles.map(statePath),
    ...(policy.weightModule && { weightModule: path.resolve(policy.weightModule) })
  }]));
}
