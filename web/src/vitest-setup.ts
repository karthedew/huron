import '@testing-library/jest-dom/vitest';
import { vi } from 'vitest';

// The test browser has no SvelteKit bootstrap. Do not inherit a developer's public settings.
vi.mock('$env/dynamic/public', () => ({ env: {} }));
