import { fireEvent, render, screen } from '@testing-library/svelte';
import { describe, expect, test, vi } from 'vitest';

import { Action, IdentityType } from '$lib/accessHandler';
import { EntityContainer } from '$lib/entityContainer.svelte';
import type { SocketIO } from '$lib/socketio.svelte';
import type { DemoResourceExtended, Identity } from '$lib/types';

import DemoResourceContainer from './DemoResourceContainer.svelte';

vi.mock('svelte/transition', () => ({ fade: () => ({ duration: 0 }) }));
vi.mock('$lib/userInterface', () => ({ initDropdown: vi.fn() }));
vi.stubGlobal('HSDropdown', { close: vi.fn() });

const identity: Identity = { id: 'user-1', name: 'Alice', type: IdentityType.USER };

const rightsIcon = (container: HTMLElement) =>
	container.querySelector(`[aria-label="${identity.name}"] + div > span`);

describe('DemoResourceContainer sharing of a pending demo resource', () => {
	test.each([
		[[Action.READ], 'icon-[tabler--eye]'],
		[[Action.READ, Action.WRITE], 'icon-[material-symbols--edit-outline-rounded]'],
		[[Action.READ, undefined], 'icon-[tabler--ban]']
	])(
		'selecting %j before submission shows the selected right and keeps one pending policy',
		async (selectedActions, expectedIcon) => {
			const socketio = new EntityContainer<DemoResourceExtended>({
				template: { name: '', description: '', access_right: Action.OWN }
			});
			const pending = socketio.createPending();
			const { container } = render(DemoResourceContainer, {
				demoResource: () => socketio.pendingEntities[0],
				identities: [identity],
				socketio: socketio as unknown as SocketIO<DemoResourceExtended>
			});
			expect(rightsIcon(container)).toHaveClass('icon-[tabler--ban]');

			for (const action of selectedActions) {
				await fireEvent.click(screen.getByRole('button', { name: action ?? 'remove' }));
			}

			expect(rightsIcon(container)).toHaveClass(expectedIcon);
			const finalAction = selectedActions.at(-1);
			expect(socketio.accessPolicies[pending.id]).toEqual(
				finalAction
					? [
							{
								resource_id: pending.id,
								identity_id: identity.id,
								action: finalAction,
								public: false
							}
						]
					: []
			);
		}
	);
});
