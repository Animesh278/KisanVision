import { render, screen } from '@testing-library/react';
import App from './App';
import './i18n';

jest.mock('./api/client', () => ({
  ApiError: class extends Error {},
  apiUrl: (p) => p,
  getHealth: () => new Promise(() => {}),
  getSupported: () => new Promise(() => {}),
  getSamples: () => new Promise(() => {}),
  createCase: jest.fn(),
  postMessage: jest.fn(),
}));

// the create-react-app placeholder test ("learn react") was replaced: it never matched this app
test('renders the app shell with navigation', () => {
  render(<App />);
  expect(screen.getAllByRole('link').length).toBeGreaterThan(0);
});
