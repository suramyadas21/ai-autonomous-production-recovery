/**
 * Dashboard React component.
 *
 * Uses React.createElement (no JSX) for direct Node.js SSR compatibility
 * without a build step. Imports dashboard utilities to process API data.
 */

import React from 'react';
import { extractDashboardItems, isDashboardReady, getDashboardSummary } from '../lib/dashboard-data.mjs';

/**
 * DashboardItem component - renders a single dashboard item card.
 */
function DashboardItem({ item }) {
  return React.createElement(
    'div',
    { className: `dashboard-item status-${item.status}`, 'data-id': item.id },
    React.createElement('h3', { className: 'item-title' }, item.title),
    React.createElement('span', { className: 'item-status' }, item.status),
    React.createElement('span', { className: 'item-priority' }, `Priority: ${item.priority}`)
  );
}

/**
 * DashboardSummary component - renders aggregate statistics.
 */
function DashboardSummary({ summary }) {
  return React.createElement(
    'div',
    { className: 'dashboard-summary' },
    React.createElement('span', { className: 'stat-total' }, `Total: ${summary.total}`),
    React.createElement('span', { className: 'stat-active' }, `Active: ${summary.active}`),
    React.createElement('span', { className: 'stat-completed' }, `Completed: ${summary.completed}`)
  );
}

/**
 * Dashboard component - main dashboard view.
 *
 * @param {Object} props
 * @param {Object|null} props.data - Dashboard data from API; may be null while loading
 */
export function Dashboard({ data }) {
  // These calls will throw if data is null and dashboard-data.mjs lacks null guards,
  // causing the component to unmount and produce a blank page.
  const items = extractDashboardItems(data);
  const ready = isDashboardReady(data);
  const summary = getDashboardSummary(data);

  if (!ready) {
    return React.createElement(
      'div',
      { className: 'dashboard-loading', id: 'dashboard-root' },
      React.createElement('p', null, 'Loading dashboard data...')
    );
  }

  return React.createElement(
    'div',
    { className: 'dashboard', id: 'dashboard-root' },
    React.createElement('h1', { className: 'dashboard-title' }, 'Recovery Platform Dashboard'),
    React.createElement(DashboardSummary, { summary }),
    React.createElement(
      'div',
      { className: 'dashboard-items' },
      ...items.map(item => React.createElement(DashboardItem, { key: item.id, item }))
    )
  );
}

export default Dashboard;
