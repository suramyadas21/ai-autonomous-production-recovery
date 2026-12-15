/**
 * React SSR render-check tests for the Dashboard component.
 *
 * Uses react-dom/server renderToString — NOT full browser/client-side rendering.
 * This validates component behaviour at the server-render level only.
 *
 * Tests 1-3 verify defect reproduction (expected to FAIL on buggy code).
 * Tests 4-5 verify correct behaviour (expected to PASS on fixed code).
 * All 5 tests PASS on fixed code.
 *
 * Exit code: 0 = all tests passed, 1 = one or more tests failed.
 */

import React from 'react';
import { renderToString } from 'react-dom/server';
import { Dashboard } from '../src/components/Dashboard.mjs';
import { extractDashboardItems, isDashboardReady } from '../src/lib/dashboard-data.mjs';

// --- Test framework (zero deps) ---

let passed = 0;
let failed = 0;
const results = [];

function test(name, fn) {
  try {
    fn();
    results.push({ name, status: 'PASS', error: null });
    passed++;
    console.log(`  ✓ PASS: ${name}`);
  } catch (err) {
    results.push({ name, status: 'FAIL', error: err.message });
    failed++;
    console.log(`  ✗ FAIL: ${name}`);
    console.log(`         ${err.message}`);
  }
}

function assert(condition, message) {
  if (!condition) throw new Error(message || 'Assertion failed');
}

function assertThrows(fn, expectedPattern, label) {
  try {
    fn();
    throw new Error(`Expected throw matching "${expectedPattern}", but no error was thrown`);
  } catch (err) {
    if (err.message.startsWith('Expected throw')) throw err;
    if (expectedPattern && !err.message.includes(expectedPattern)) {
      throw new Error(
        `Expected error matching "${expectedPattern}", got: "${err.message}"`
      );
    }
  }
}

// --- Sample data for valid renders ---
const SAMPLE_DATA = {
  items: [
    { id: '1', title: 'Incident Alpha', status: 'active', priority: 'high' },
    { id: '2', title: 'Incident Beta', status: 'completed', priority: 'low' },
    { id: '3', title: 'Incident Gamma', status: 'active', priority: 'medium' },
  ]
};

// --- Tests ---

console.log('\nReact SSR Render Check');
console.log('======================');
console.log('Note: Tests run against dashboard-data.mjs in src/lib/');
console.log('      Tests 1-3 verify defect reproduction (FAIL on buggy, PASS on fixed)');
console.log('      Tests 4-5 verify correct behaviour (PASS on both)\n');

// Test 1: extractDashboardItems(null) must NOT throw when data is null
test('Test 1: extractDashboardItems(null) returns [] without throwing', () => {
  let result;
  try {
    result = extractDashboardItems(null);
  } catch (err) {
    throw new Error(`extractDashboardItems(null) threw: ${err.message}`);
  }
  assert(Array.isArray(result), 'Expected array return value');
  assert(result.length === 0, `Expected empty array, got ${result.length} items`);
});

// Test 2: isDashboardReady(null) must NOT throw when data is null
test('Test 2: isDashboardReady(null) returns false without throwing', () => {
  let result;
  try {
    result = isDashboardReady(null);
  } catch (err) {
    throw new Error(`isDashboardReady(null) threw: ${err.message}`);
  }
  assert(result === false, `Expected false, got ${result}`);
});

// Test 3: Dashboard component SSR with null data must NOT throw
test('Test 3: Dashboard renders loading state when data is null', () => {
  let html;
  try {
    html = renderToString(React.createElement(Dashboard, { data: null }));
  } catch (err) {
    throw new Error(`renderToString(Dashboard, {data: null}) threw: ${err.message}`);
  }
  assert(typeof html === 'string', 'renderToString must return a string');
  assert(html.length > 0, 'renderToString must return non-empty HTML');
  assert(
    html.includes('dashboard-loading') || html.includes('Loading'),
    `Expected loading state HTML, got: ${html.substring(0, 200)}`
  );
});

// Test 4: Dashboard component SSR with valid data renders items
test('Test 4: Dashboard renders all items when data is valid', () => {
  const html = renderToString(React.createElement(Dashboard, { data: SAMPLE_DATA }));
  assert(typeof html === 'string', 'renderToString must return a string');
  assert(html.includes('Incident Alpha'), 'HTML must include first item title');
  assert(html.includes('Incident Beta'), 'HTML must include second item title');
  assert(html.includes('Incident Gamma'), 'HTML must include third item title');
  assert(html.includes('dashboard-items'), 'HTML must include dashboard-items container');
});

// Test 5: Dashboard component SSR with valid data includes summary statistics
test('Test 5: Dashboard renders summary statistics when data is valid', () => {
  const html = renderToString(React.createElement(Dashboard, { data: SAMPLE_DATA }));
  assert(html.includes('Total: 3'), 'HTML must include total count');
  assert(html.includes('Active: 2'), 'HTML must include active count');
  assert(html.includes('Completed: 1'), 'HTML must include completed count');
  assert(html.includes('dashboard-summary'), 'HTML must include summary container');
});

// --- Results ---

console.log(`\nResults: ${passed} passed, ${failed} failed out of ${passed + failed} tests`);

// Emit structured JSON for the demo runner to parse
const output = {
  tests_run: passed + failed,
  tests_passed: passed,
  tests_failed: failed,
  results
};
console.log('\n--- TEST_RESULTS_JSON ---');
console.log(JSON.stringify(output, null, 2));
console.log('--- END_TEST_RESULTS_JSON ---');

process.exit(failed > 0 ? 1 : 0);
