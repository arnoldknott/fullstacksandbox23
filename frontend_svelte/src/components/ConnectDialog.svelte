<script lang="ts" module>
	import { Action } from '$lib/accessHandler';
	import type { SocketIO } from '$lib/socketio.svelte';
	import type { AnyEntityExtended, Hierarchy } from '$lib/types';

	export type ConnectableType =
		'presentation' | 'question' | 'text' | 'number' | 'link' | 'file' | 'message' | 'numerical';

	/**
	 * Related entity types offered for connections:
	 * a passed SocketIO instance is used as is (e.g. pre-loaded via REST snapshot),
	 * `true` opens an own connection inside the component, unlisted types are not offered.
	 */
	export type RelatedConnections = Partial<Record<ConnectableType, SocketIO | true>>;

	// Mirrors ResourceHierarchy.relations in backend/src/models/access.py:
	export const resourceRelations: Record<ConnectableType, ConnectableType[]> = {
		presentation: ['question', 'text', 'number', 'file'],
		text: ['text', 'link', 'number', 'file'],
		number: ['text', 'number', 'file'],
		link: ['file'],
		file: ['text', 'number', 'link', 'file'],
		question: ['message', 'numerical'],
		message: [],
		numerical: []
	};

	export const connectableTypes = Object.keys(resourceRelations) as ConnectableType[];

	// Same icons as in the sidebar, where the type has an entry there:
	export const typeIcons: Record<ConnectableType, string> = {
		presentation: 'fa6-solid:chalkboard',
		question: 'codicon:question',
		text: 'andrsrxn:text',
		number: 'tabler:number',
		link: 'tabler:link',
		file: 'tabler:file',
		message: 'tabler:message',
		numerical: 'tabler:math-function'
	};

	export const typeOfNamespace = (namespace?: string): ConnectableType | undefined => {
		const type = namespace?.replace(/^\//, '');
		return connectableTypes.find((candidate) => candidate === type);
	};

	export const parentTypesOf = (type: ConnectableType): ConnectableType[] =>
		connectableTypes.filter((parentType) => resourceRelations[parentType].includes(type));

	/** New entities connect through pending hierarchies, existing ones need own, write or connect access. */
	export const canConnect = (socketio: SocketIO, id: string) =>
		id.startsWith('new_') ||
		socketio.accessRights[id] === Action.OWN ||
		socketio.accessRights[id] === Action.WRITE ||
		socketio.accessRights[id] === Action.CONNECT;

	/** Own connections (`true`) for every type that can be a parent or a child of `type`. */
	export const ownConnectionsFor = (type?: ConnectableType): RelatedConnections =>
		type
			? Object.fromEntries(
					[...parentTypesOf(type), ...resourceRelations[type]].map((related) => [related, true])
				)
			: {};

	type Row = 'parents' | 'middle' | 'children';

	type Item = {
		id: string;
		type: ConnectableType;
		entity: AnyEntityExtended;
		// link to the current entity (parents, children) or to the active parent (middle row):
		link?: Hierarchy;
	};
</script>

<script lang="ts">
	import Icon from '@iconify/svelte';
	import { onDestroy, tick, untrack } from 'svelte';
	import type { Attachment } from 'svelte/attachments';
	import { cubicOut } from 'svelte/easing';
	import { Tween } from 'svelte/motion';

	import { page } from '$app/state';
	import ActionButton from '$components/ActionButton.svelte';
	import CategoryBadge from '$components/CategoryBadge.svelte';
	import { SocketIO as SocketIOClass } from '$lib/socketio.svelte';
	import { initTooltip } from '$lib/userInterface';

	let {
		socketio,
		resourceId,
		related = {}
	}: {
		socketio: SocketIO;
		resourceId: string;
		related?: RelatedConnections;
	} = $props();

	const TRACK_PADDING = 1.5; // rem - room for the stacked tiles at both ends of a row

	// Built once: the SocketIO constructor relies on component context.
	const { ownType, sockets, ownedSockets } = untrack(() => {
		const ownType = typeOfNamespace(socketio.namespace);
		const sockets: Partial<Record<ConnectableType, SocketIO>> = {};
		const ownedSockets: SocketIO[] = [];
		// Connections scoped to a parent only hold that parent's tree - candidates need all entities of the type:
		const connect = (type: ConnectableType, connection: SocketIO | true) => {
			if (connection !== true && !connection.parentId) {
				sockets[type] = connection;
				return;
			}
			const socket = new SocketIOClass({
				namespace: `/${type}`,
				sessionId: page.data.session?.sessionId,
				queryParams: { 'request-access-data': true }
			});
			// Namespaces transfer no collection on connect - the read without an id requests it (again after reconnects):
			socket.client.on('connect', () => socket.client.emit('read'));
			sockets[type] = socket;
			ownedSockets.push(socket);
		};
		if (ownType) {
			connect(ownType, socketio);
			const relatedTypes = new Set([...parentTypesOf(ownType), ...resourceRelations[ownType]]);
			for (const [type, connection] of Object.entries(related) as [
				ConnectableType,
				SocketIO | true
			][]) {
				if (relatedTypes.has(type) && type !== ownType) connect(type, connection);
			}
		}
		return { ownType, sockets, ownedSockets };
	});
	const allSockets = Object.values(sockets).filter((socket) => socket !== undefined);
	// A pending entity and its pending links live only in the passed connection until it is submitted:
	const pending = $derived(resourceId.startsWith('new_'));
	const linkSockets = untrack(() =>
		allSockets.includes(socketio) ? allSockets : [...allSockets, socketio]
	);

	onDestroy(() => {
		for (const socket of ownedSockets) socket.client.disconnect();
	});

	const parentTypes = ownType ? parentTypesOf(ownType).filter((type) => sockets[type]) : [];
	const childTypes = ownType ? resourceRelations[ownType].filter((type) => sockets[type]) : [];

	type OuterRow = 'parents' | 'children';
	let hiddenTypes = $state<Record<OuterRow, ConnectableType[]>>({ parents: [], children: [] });
	const shown = (row: OuterRow, type: ConnectableType) => !hiddenTypes[row].includes(type);
	const toggleType = (row: OuterRow, type: ConnectableType) => {
		hiddenTypes[row] = shown(row, type)
			? [...hiddenTypes[row], type]
			: hiddenTypes[row].filter((hidden) => hidden !== type);
	};

	type ConnectionFilter = 'connected' | 'all' | 'unconnected';
	let connectionFilter = $state<Record<OuterRow, ConnectionFilter>>({
		parents: 'all',
		children: 'all'
	});

	let textFilter = $state<Record<Row, string>>({ parents: '', middle: '', children: '' });
	let textFilterOpen = $state<Row>();
	const textFilterFields: Partial<Record<Row, HTMLElement>> = $state({});
	const matchesText = (row: Row, item: Item) => {
		const query = textFilter[row].trim().toLowerCase();
		if (!query) return true;
		return [tileName(item.entity), categoryOf(item.entity) ?? '', item.type].some((text) =>
			text.toLowerCase().includes(query)
		);
	};
	const closeTextFilterOnFocusLeave = (row: Row) => (event: FocusEvent) => {
		const next = event.relatedTarget as Node | null;
		if (next && !textFilterFields[row]?.contains(next)) textFilterOpen = undefined;
	};
	// Clicks on non-focusable areas move no focus, so a click anywhere outside the open field closes it:
	$effect(() => {
		const row = textFilterOpen;
		if (!row) return;
		const close = (event: PointerEvent) => {
			if (!textFilterFields[row]?.contains(event.target as Node)) textFilterOpen = undefined;
		};
		window.addEventListener('pointerdown', close, true);
		return () => window.removeEventListener('pointerdown', close, true);
	});

	// Look of the vertical selector groups, following the view selector in EntitySection:
	const selectorClasses = (pressed: boolean, index: number, count: number) => [
		'btn btn-square join-item btn-secondary btn-gradient btn-sm shadow-outline shadow',
		index === 0 && 'rounded-t-full',
		index === count - 1 && 'rounded-b-full',
		!pressed && 'opacity-60'
	];

	const linkKey = (link: Pick<Hierarchy, 'parent_id' | 'child_id'>) =>
		`${link.parent_id}:${link.child_id}`;

	const links = $derived.by(() => {
		const unique = new Map<string, Hierarchy>();
		for (const socket of linkSockets)
			for (const hierarchies of Object.values(socket.hierarchies))
				for (const link of hierarchies ?? [])
					if (!unique.has(linkKey(link))) unique.set(linkKey(link), link);
		return [...unique.values()];
	});

	const entityOf = (id: string, types: ConnectableType[]): Item | undefined => {
		for (const type of types) {
			const entity = sockets[type]?.entities.find((candidate) => candidate.id === id);
			if (entity) return { id, type, entity };
		}
	};

	const byOrder = (first: Hierarchy, second: Hierarchy) =>
		(first.order ?? Infinity) - (second.order ?? Infinity);

	// Parent links have no order - parents sort by their creation (or last modification) date,
	// parents without dates follow in arrival order:
	const arrivalRanks = new Map<string, number>();
	const arrivalRank = (link: Hierarchy) => {
		if (!arrivalRanks.has(linkKey(link))) arrivalRanks.set(linkKey(link), arrivalRanks.size);
		return arrivalRanks.get(linkKey(link))!;
	};
	const dateOf = ({ entity }: Item) => {
		const date = entity.creation_date ?? entity.last_modified_date;
		const time = date ? new Date(date).getTime() : NaN;
		return Number.isNaN(time) ? Infinity : time;
	};
	const byParentDate = (first: Item & { link: Hierarchy }, second: Item & { link: Hierarchy }) =>
		dateOf(first) - dateOf(second) || arrivalRank(first.link) - arrivalRank(second.link);

	const current: Item | undefined = $derived.by(() => {
		if (!ownType) return;
		if (!pending) return entityOf(resourceId, [ownType]);
		const entity = [...socketio.pendingEntities, ...socketio.submittedEntities].find(
			(candidate) => candidate.id === resourceId
		);
		return entity && { id: resourceId, type: ownType, entity };
	});

	const childrenOf = (parentId: string, types: ConnectableType[]): Item[] =>
		links
			.filter((link) => link.parent_id === parentId)
			.sort(byOrder)
			.map((link) => {
				// A pending current entity is not among the loaded entities:
				const item =
					link.child_id === resourceId && current ? current : entityOf(link.child_id, types);
				return item && { ...item, link };
			})
			.filter((item) => item !== undefined);

	const connectedChildren = $derived(childrenOf(resourceId, childTypes));

	const connectedParents = $derived(
		links
			.filter((link) => link.child_id === resourceId)
			.map((link) => {
				const item = entityOf(link.parent_id, parentTypes);
				return item && { ...item, link };
			})
			.filter((item) => item !== undefined)
			.sort(byParentDate)
	);

	const potentialOf = (row: OuterRow, types: ConnectableType[], excluded: Set<string>): Item[] =>
		types
			.filter((type) => shown(row, type))
			.flatMap((type) =>
				(sockets[type]?.entities ?? []).map((entity) => ({ id: entity.id, type, entity }))
			)
			.filter((item) => !excluded.has(item.id));

	const filtered = (row: OuterRow, connected: Item[], potential: Item[]): Item[] =>
		[
			...(connectionFilter[row] !== 'unconnected' ? connected : []),
			...(connectionFilter[row] !== 'connected' ? potential : [])
		].filter((item) => matchesText(row, item));

	const parentItems: Item[] = $derived.by(() => {
		const excluded = new Set([resourceId, ...connectedChildren.map((item) => item.id)]);
		const connected = connectedParents.filter((item) => shown('parents', item.type));
		for (const item of connectedParents) excluded.add(item.id);
		return filtered('parents', connected, potentialOf('parents', parentTypes, excluded));
	});

	const childItems: Item[] = $derived.by(() => {
		const excluded = new Set([resourceId, ...connectedParents.map((item) => item.id)]);
		const connected = connectedChildren.filter((item) => shown('children', item.type));
		for (const item of connectedChildren) excluded.add(item.id);
		return filtered('children', connected, potentialOf('children', childTypes, excluded));
	});

	const centers: Record<Row, Tween<number>> = {
		parents: new Tween(0, { duration: 350, easing: cubicOut }),
		middle: new Tween(0, { duration: 350, easing: cubicOut }),
		children: new Tween(0, { duration: 350, easing: cubicOut })
	};

	// The carousels stop anywhere - the parent closest to the middle is the active one:
	const activeParentIndex = $derived(Math.round(centers.parents.current));
	const activeParent = $derived(
		parentItems[activeParentIndex]?.link ? parentItems[activeParentIndex] : undefined
	);

	// The siblings of the current entity in their order, when a connected parent is in the middle:
	const middleItems: Item[] = $derived.by(() => {
		if (!current) return [];
		if (!activeParent) return [current];
		const siblings = childrenOf(
			activeParent.id,
			connectableTypes.filter((type) => sockets[type])
		);
		// The current entity always stays, the filter only thins out its siblings:
		return siblings.some((item) => item.id === resourceId)
			? siblings.filter((item) => item.id === resourceId || matchesText('middle', item))
			: [current];
	});
	const currentIndex = $derived(middleItems.findIndex((item) => item.id === resourceId));

	const rowItems = $derived<Record<Row, Item[]>>({
		parents: parentItems,
		middle: middleItems,
		children: childItems
	});

	const clampCenter = (row: Row, value: number) =>
		Math.min(Math.max(0, rowItems[row].length - 1), Math.max(0, value));
	const scrollTo = (row: Row, value: number, animated = true) =>
		centers[row].set(clampCenter(row, value), animated ? undefined : { duration: 0 });
	const step = (row: Row, direction: -1 | 1) => scrollTo(row, centers[row].target + direction);

	$effect(() => {
		const index = Math.max(0, currentIndex);
		untrack(() => scrollTo('middle', index));
	});

	// Keep the centers inside the rows, when items disappear (filter, unlink):
	$effect(() => {
		for (const row of ['parents', 'children'] as Row[]) {
			const last = Math.max(0, rowItems[row].length - 1);
			untrack(() => {
				if (centers[row].target > last) scrollTo(row, last);
			});
		}
	});

	let pendingFocus = $state<{ row: Row; id: string } | undefined>();
	$effect(() => {
		if (!pendingFocus) return;
		const index = rowItems[pendingFocus.row].findIndex((item) => item.id === pendingFocus?.id);
		if (index > -1) {
			const row = pendingFocus.row;
			untrack(() => {
				scrollTo(row, index);
				pendingFocus = undefined;
			});
		}
	});

	// Geometry, measured relative to the stack container:
	type Rect = { left: number; top: number; width: number; height: number };
	let stack = $state<HTMLDivElement>();
	let tracks = $state<Partial<Record<Row, HTMLDivElement>>>({});
	let geometry = $state<Partial<Record<Row, Rect>>>({});
	let rem = $state(16);

	const measure = () => {
		rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
		const measured: Partial<Record<Row, Rect>> = {};
		for (const [row, track] of Object.entries(tracks) as [Row, HTMLDivElement | undefined][])
			if (track)
				measured[row] = {
					left: track.offsetLeft,
					top: track.offsetTop,
					width: track.offsetWidth,
					height: track.offsetHeight
				};
		geometry = measured;
	};

	$effect(() => {
		if (!stack) return;
		void Object.values(tracks);
		const observer = new ResizeObserver(measure);
		observer.observe(stack);
		measure();
		return () => observer.disconnect();
	});

	const innerWidth = $derived(Math.max(0, (geometry.middle?.width ?? 0) - 2 * TRACK_PADDING * rem));
	// Odd number, so the selection sits in the middle - at least 160px per fully visible tile:
	const visibleCount = $derived.by(() => {
		const count = Math.max(1, Math.floor(innerWidth / 160));
		return count % 2 === 0 ? count - 1 : count;
	});
	const sideCount = $derived((visibleCount - 1) / 2);
	const slotWidth = $derived(innerWidth / visibleCount);
	const tileWidth = $derived(Math.min(256, Math.max(0, slotWidth - 0.75 * rem)));

	// Dragging a tile swipes the row, dragging its reorder handle lifts it for re-ordering.
	// Horizontal wheel / touchpad gestures scroll the row as well:
	const swipe =
		(row: Row): Attachment<HTMLElement> =>
		(track) => {
			let start: { x: number; center: number; pointerId: number } | undefined;
			let moved = false;
			let edgeFrame: number | undefined;
			const trackX = (clientX: number) => clientX - track.getBoundingClientRect().left;
			const stopEdgeScroll = () => {
				if (edgeFrame !== undefined) cancelAnimationFrame(edgeFrame);
				edgeFrame = undefined;
			};
			// Scrolls the row while the lifted tile is held close to one of its ends:
			const edgeScroll = () => {
				edgeFrame = undefined;
				if (!lifted || lifted.row !== row) return;
				const zone = 2 * TRACK_PADDING * rem;
				const direction = lifted.x < zone ? -1 : lifted.x > track.offsetWidth - zone ? 1 : 0;
				if (direction === 0) return;
				scrollTo(row, centers[row].current + direction * 0.04, false);
				edgeFrame = requestAnimationFrame(edgeScroll);
			};
			const onPointerDown = (event: PointerEvent) => {
				if (event.button !== 0) return;
				start = { x: event.clientX, center: centers[row].current, pointerId: event.pointerId };
				moved = false;
				if (!(event.target as Element).closest('[data-reorder-handle]')) return;
				const tile = (event.target as Element).closest<HTMLElement>('[data-index]');
				if (!tile) return;
				event.preventDefault();
				moved = true;
				track.setPointerCapture(event.pointerId);
				const x = trackX(event.clientX);
				lifted = {
					row,
					id: tile.dataset.id!,
					from: Number(tile.dataset.index),
					grab: x - tile.offsetLeft,
					x
				};
			};
			const onPointerMove = (event: PointerEvent) => {
				if (!start || event.pointerId !== start.pointerId || slotWidth <= 0) return;
				if (lifted?.row === row) {
					lifted.x = trackX(event.clientX);
					if (edgeFrame === undefined) edgeFrame = requestAnimationFrame(edgeScroll);
					return;
				}
				const distance = event.clientX - start.x;
				if (!moved && Math.abs(distance) < 5) return;
				if (!moved) {
					moved = true;
					track.setPointerCapture(event.pointerId);
				}
				scrollTo(row, start.center - distance / slotWidth, false);
			};
			const onPointerUp = (event: PointerEvent) => {
				stopEdgeScroll();
				start = undefined;
				if (lifted?.row !== row) return;
				if (event.type === 'pointerup') drop();
				lifted = undefined;
			};
			// a swipe or a drop must not count as click on the tile underneath:
			const onClick = (event: MouseEvent) => {
				if (!moved) return;
				moved = false;
				event.stopPropagation();
				event.preventDefault();
			};
			const onWheel = (event: WheelEvent) => {
				if (Math.abs(event.deltaX) <= Math.abs(event.deltaY) || slotWidth <= 0) return;
				event.preventDefault();
				scrollTo(row, centers[row].current + event.deltaX / slotWidth, false);
			};
			// While a tile is lifted, touch moves must neither scroll the page nor cancel the pointer:
			const onTouchMove = (event: TouchEvent) => {
				if (lifted?.row === row) event.preventDefault();
			};
			track.addEventListener('pointerdown', onPointerDown);
			track.addEventListener('pointermove', onPointerMove);
			track.addEventListener('pointerup', onPointerUp);
			track.addEventListener('pointercancel', onPointerUp);
			track.addEventListener('click', onClick, true);
			track.addEventListener('wheel', onWheel, { passive: false });
			track.addEventListener('touchmove', onTouchMove, { passive: false });
			return () => {
				stopEdgeScroll();
				track.removeEventListener('pointerdown', onPointerDown);
				track.removeEventListener('pointermove', onPointerMove);
				track.removeEventListener('pointerup', onPointerUp);
				track.removeEventListener('pointercancel', onPointerUp);
				track.removeEventListener('click', onClick, true);
				track.removeEventListener('wheel', onWheel);
				track.removeEventListener('touchmove', onTouchMove);
			};
		};

	type Placement = {
		left: number;
		drop: number;
		depth: number;
		scale: number;
		opacity: number;
		z: number;
	};

	// Fully visible tiles get a slot, tiles beyond the slots stack up at the ends of the row.
	// Each stacked layer follows FlyonUI's stack-bottom-start / stack-bottom-end look:
	// 7 % of the tile size outwards and down, 5 % smaller, the layers behind at 60 % opacity.
	const place = (index: number, center: number): Placement => {
		const layers = 2; // stacked tiles behind the last fully visible one
		const shift = 0.07; // share of the tile size per stacked layer
		const stackedOpacity = 0.6;
		const offset = index - center;
		const side = Math.sign(offset);
		const depth = Math.max(0, Math.abs(offset) - sideCount);
		const stacked = Math.min(depth, layers);
		const slot = side * Math.min(Math.abs(offset), sideCount);
		return {
			left:
				TRACK_PADDING * rem +
				innerWidth / 2 +
				slot * slotWidth +
				side * stacked * shift * tileWidth,
			drop: stacked * shift,
			depth,
			scale: 1 - stacked * 0.05,
			opacity:
				depth <= layers
					? 1 - (depth / layers) * (1 - stackedOpacity)
					: Math.max(0, stackedOpacity * (layers + 1 - depth)),
			z: 100 - Math.round(Math.abs(offset) * 10)
		};
	};

	// The lifted tile follows the pointer instead of its slot:
	const liftedLeft = (row: Row, index: number) =>
		lifted?.row === row && lifted.from === index ? lifted.x - lifted.grab : undefined;

	const tileStyle = (row: Row, index: number, placement: Placement) => {
		const left = liftedLeft(row, index);
		return left === undefined
			? `left: ${placement.left}px; width: ${tileWidth}px; z-index: ${placement.z}; opacity: ${placement.opacity}; transform: translateX(-50%) translateY(${placement.drop * 100}%) scale(${placement.scale});`
			: `left: ${left}px; width: ${tileWidth}px; z-index: 250; transform: translateX(-50%) translateY(-0.5rem) rotate(2deg);`;
	};

	type Anchor = { x: number; y: number };
	// Connections land on the tile edge, or on the outer tip of the connect button sticking out of it:
	const anchor = (
		row: Row,
		index: number,
		edge: 'top' | 'bottom',
		onButton = false
	): Anchor | undefined => {
		const rect = geometry[row];
		if (!rect || index < 0) return;
		const placement = place(index, centers[row].current);
		const left = liftedLeft(row, index);
		if (left !== undefined) {
			const lift = 0.5 * rem;
			return {
				x: rect.left + left,
				y: edge === 'top' ? rect.top - lift : rect.top + rect.height - lift
			};
		}
		const inset = (rect.height * (1 - placement.scale)) / 2 + placement.drop * rect.height;
		// half of the medium action button (btn-md: 38px):
		const overhang = onButton ? 1.1875 * rem * placement.scale : 0;
		return {
			x: rect.left + placement.left,
			y:
				edge === 'top'
					? rect.top + inset - overhang
					: rect.top + rect.height - inset + 2 * placement.drop * rect.height + overhang
		};
	};

	// Fully visible tiles keep their connection at full opacity, each visible stack layer at its own
	// lower one. All tiles hidden behind a stack share a single faintest line: solid, if any of them
	// inherits, otherwise dotted for the connections without inheritance:
	const lineFades = (row: Row, items: Item[]) => {
		const layerOpacities = [0.75, 0.55, 0.4]; // front to back
		const fades = new Map<number, number>();
		const hidden = new Map<number, { index: number; depth: number; inherit: boolean }>();
		items.forEach((item, index) => {
			if (!item.link) return;
			if (liftedLeft(row, index) !== undefined) return fades.set(index, 1);
			const { depth } = place(index, centers[row].current);
			if (depth <= 0) return fades.set(index, 1);
			const layer = Math.ceil(depth);
			if (layer <= layerOpacities.length) return fades.set(index, layerOpacities[layer - 1]);
			const side = Math.sign(index - centers[row].current);
			const inherit = item.link.inherit ?? false;
			const shown = hidden.get(side);
			if (
				!shown ||
				(inherit && !shown.inherit) ||
				(inherit === shown.inherit && depth < shown.depth)
			)
				hidden.set(side, { index, depth, inherit });
		});
		for (const { index } of hidden.values()) fades.set(index, 0.25);
		return fades;
	};

	type Line = {
		key: string;
		from: Anchor;
		to: Anchor;
		fade: number;
		link: Hierarchy;
		socket: SocketIO;
		options: boolean;
		parentName: string;
		childName: string;
	};

	const socketOf = (type: ConnectableType) => sockets[type] ?? socketio;

	const lines = $derived.by(() => {
		const result: Line[] = [];
		const currentTop = anchor('middle', currentIndex, 'top');
		const currentBottom = anchor(
			'middle',
			currentIndex,
			'bottom',
			draggable('middle', middleItems[currentIndex])
		);
		if (!current || !currentTop || !currentBottom) return result;
		const currentName = tileName(current.entity);
		const parentFades = lineFades('parents', parentItems);
		parentItems.forEach((item, index) => {
			const from = anchor('parents', index, 'bottom', true);
			const fade = parentFades.get(index);
			if (item.link && from && fade)
				result.push({
					key: linkKey(item.link),
					from,
					to: currentTop,
					fade,
					link: item.link,
					socket: socketOf(ownType!),
					options: true,
					parentName: tileName(item.entity),
					childName: currentName
				});
		});
		const activeFrom = activeParent && anchor('parents', activeParentIndex, 'bottom', true);
		if (activeParent && activeFrom) {
			const siblingFades = lineFades('middle', middleItems);
			middleItems.forEach((item, index) => {
				const to = anchor('middle', index, 'top');
				const fade = siblingFades.get(index);
				if (to && fade && item.link && item.id !== resourceId)
					result.push({
						key: linkKey(item.link),
						from: activeFrom,
						to,
						fade,
						link: item.link,
						socket: socketOf(item.type),
						options: false,
						parentName: tileName(activeParent.entity),
						childName: tileName(item.entity)
					});
			});
		}
		const childFades = lineFades('children', childItems);
		childItems.forEach((item, index) => {
			const to = anchor('children', index, 'top', true);
			const fade = childFades.get(index);
			if (item.link && to && fade)
				result.push({
					key: linkKey(item.link),
					from: currentBottom,
					to,
					fade,
					link: item.link,
					socket: socketOf(item.type),
					options: true,
					parentName: currentName,
					childName: tileName(item.entity)
				});
		});
		return result;
	});

	const curve = ({ from, to }: Line) => {
		const middle = (from.y + to.y) / 2;
		return `M ${from.x} ${from.y} C ${from.x} ${middle}, ${to.x} ${middle}, ${to.x} ${to.y}`;
	};

	const tileName = (entity: AnyEntityExtended): string => {
		const record = entity as unknown as Record<string, unknown>;
		for (const field of ['name', 'question', 'content', 'url', 'path', 'value']) {
			const value = record[field];
			if (value !== undefined && value !== null && String(value).trim() !== '')
				return String(value)
					.replace(/<[^>]*>/g, ' ')
					.trim();
		}
		return entity.id;
	};

	const categoryOf = (entity: AnyEntityExtended): string | undefined =>
		(entity as { category?: string | null }).category || undefined;

	// Updates all local copies of a link, as every socket holding one of both ends stores it:
	const updateLink = (link: Hierarchy, changes: Partial<Hierarchy>) => {
		for (const socket of linkSockets)
			for (const hierarchies of Object.values(socket.hierarchies))
				for (const candidate of hierarchies ?? [])
					if (linkKey(candidate) === linkKey(link)) Object.assign(candidate, changes);
	};

	let openLinkKey = $state<string | undefined>();

	const toggleConnection = (row: OuterRow, item: Item) => {
		if (!ownType) return;
		const [childId, parentId, socket] =
			row === 'parents'
				? [resourceId, item.id, socketOf(ownType)]
				: [item.id, resourceId, socketOf(item.type)];
		if (item.link) {
			if (pending) socketio.removePendingHierarchy(resourceId, parentId, childId);
			else socket.unlink(childId, parentId);
			if (openLinkKey === linkKey(item.link)) openLinkKey = undefined;
		} else {
			if (pending) {
				// New children go to the end, like the backend appends them:
				const order =
					row === 'children'
						? Math.max(0, ...connectedChildren.map((child) => child.link?.order ?? 0)) + 1
						: undefined;
				socketio.addPendingHierarchy(resourceId, {
					parent_id: parentId,
					child_id: childId,
					inherit: false,
					...(order !== undefined ? { order } : {})
				});
			} else socket.link(childId, parentId, false);
			pendingFocus = { row, id: item.id };
		}
	};

	const changeLink = (line: Line, changes: Pick<Hierarchy, 'inherit' | 'label'>) => {
		updateLink(line.link, changes);
		if (!pending) line.socket.changeLink(line.link.child_id, line.link.parent_id, changes);
	};

	// A lifted tile is re-ordered among the connected tiles of its row:
	type Lifted = { row: Row; id: string; from: number; grab: number; x: number };
	let lifted = $state<Lifted | undefined>();
	const connectedCount = (row: Row) => rowItems[row].filter((item) => item.link).length;

	// The gap in front of which the lifted tile lands - decided by the side of the closest tile center:
	const landingGap = $derived.by(() => {
		if (!lifted || slotWidth <= 0) return;
		const fraction =
			centers[lifted.row].current + (lifted.x - TRACK_PADDING * rem - innerWidth / 2) / slotWidth;
		const gap = Math.min(Math.max(0, Math.round(fraction + 0.5)), connectedCount(lifted.row));
		return gap === lifted.from || gap === lifted.from + 1 ? undefined : gap;
	});
	const landingX = (row: Row, gap: number) => {
		const center = centers[row].current;
		return (place(gap - 1, center).left + place(gap, center).left) / 2;
	};

	const drop = () => {
		if (lifted && landingGap !== undefined) reorder(lifted.row, lifted.from, landingGap);
	};
	// Optimistic: the order changes locally, the `moved` status re-reads the affected entities.
	const persistMove = (moved: Hierarchy, position: 'before' | 'after', anchor: Hierarchy) => {
		const { parent_id: parentId, child_id: childId } = moved;
		// Pending links are created with the entity and carry their order already:
		if ([parentId, childId, anchor.child_id].some((id) => id.startsWith('new_'))) return;
		const socket = socketOf(entityOf(childId, connectableTypes)?.type ?? ownType!);
		socket.move(childId, position, parentId, anchor.child_id);
	};
	const reorder = (row: Row, from: number, gap: number) => {
		const shownLinks = rowItems[row].filter((item) => item.link).map((item) => item.link!);
		if (gap < 0 || gap > shownLinks.length || gap === from || gap === from + 1) return false;
		const moved = shownLinks[from];
		// Placed next to a shown neighbour, so children hidden by a selector or filter keep their
		// place relative to the shown ones - and the backend's `move` gives the same full order:
		const [position, anchor] =
			gap < shownLinks.length
				? (['before', shownLinks[gap]] as const)
				: (['after', shownLinks[shownLinks.length - 1]] as const);
		const ordered = links
			.filter((link) => link.parent_id === moved.parent_id && linkKey(link) !== linkKey(moved))
			.sort(byOrder);
		const anchorIndex = ordered.findIndex((link) => linkKey(link) === linkKey(anchor));
		ordered.splice(position === 'before' ? anchorIndex : anchorIndex + 1, 0, moved);
		ordered.forEach((link, index) => updateLink(link, { order: index + 1 }));
		persistMove(moved, position, anchor);
		return true;
	};
	// The backend appends a pending entity's parent links on save, so its siblings stay unsorted until then:
	const draggable = (row: Row, item?: Item) =>
		row !== 'parents' && item?.link !== undefined && !(row === 'middle' && pending);

	// Only one options pill is open at a time, so single element references suffice:
	let optionsPill = $state<HTMLElement>();
	let inheritTooltip = $state<HTMLElement>();
	let inheritTooltipPinned = false;
	let lastPointerType = '';

	// Keyboard: close when focus moves elsewhere. Touch browsers (iOS) may blur without a new
	// focus target when tapping a button, so a missing relatedTarget must not close the pill:
	const closeOptionsOnFocusLeave = (event: FocusEvent) => {
		const next = event.relatedTarget as Node | null;
		if (next && !optionsPill?.contains(next)) openLinkKey = undefined;
	};

	const hideInheritTooltip = () => {
		if (inheritTooltipPinned && inheritTooltip) window.HSTooltip.hide(inheritTooltip);
		inheritTooltipPinned = false;
	};

	// Mouse and pen hover show the tooltip; touch has no hover, so the tap pins it open:
	const toggleInherit = (line: Line, inherit: boolean) => {
		changeLink(line, { inherit: !inherit });
		if (lastPointerType === 'touch' && inheritTooltip) {
			window.HSTooltip.show(inheritTooltip);
			inheritTooltipPinned = true;
		}
	};

	// Mouse clicks and touch taps outside close the pinned tooltip and the options pill:
	const closeOnOutsidePointer = (event: PointerEvent) => {
		const target = event.target as Node;
		if (!inheritTooltip?.contains(target)) hideInheritTooltip();
		if (openLinkKey && !optionsPill?.contains(target)) openLinkKey = undefined;
	};
</script>

<svelte:document onpointerdown={closeOnOutsidePointer} />

{#snippet tile(row: Row, item: Item, index: number)}
	{@const placement = place(index, centers[row].current)}
	{@const isCurrent = item.id === resourceId}
	{@const canDrag = draggable(row, item)}
	{@const name = tileName(item.entity)}
	{@const category = categoryOf(item.entity)}
	{@const focusable = placement.depth > 0 ? -1 : 0}
	{@const isLifted = liftedLeft(row, index) !== undefined}
	<div
		class={[
			'card absolute top-0 h-full rounded-xl border-[1px] shadow-md transition-shadow',
			isCurrent
				? 'border-primary bg-primary-container text-primary-container-content shadow-outline'
				: 'border-outline-variant bg-base-200 shadow-outline-variant',
			placement.opacity === 0 && !isLifted && 'pointer-events-none',
			isLifted && 'cursor-grabbing shadow-xl'
		]}
		style={tileStyle(row, index, placement)}
		role="listitem"
		data-index={index}
		data-id={item.id}
	>
		<button
			type="button"
			class="absolute inset-0 cursor-[inherit] rounded-xl"
			aria-label="Show {name}"
			tabindex={focusable}
			onclick={() => scrollTo(row, index)}
		></button>
		<div
			class={[
				'pointer-events-none flex h-full min-w-0 flex-col gap-1.5 px-3',
				row === 'children' ? 'pt-6' : 'pt-3',
				row === 'parents' || canDrag ? 'pb-6' : 'pb-3'
			]}
		>
			<div class="flex min-w-0 items-center gap-3">
				<Icon
					icon={typeIcons[item.type]}
					class={['size-5 shrink-0', isCurrent ? 'text-primary' : 'text-secondary']}
				/>
				{#if category}
					<span class="flex min-w-0">
						<CategoryBadge {category} {name} size="medium" disabled />
					</span>
				{/if}
			</div>
			<!-- Ends with an ellipsis when cut after the third line; long words such as URLs break anywhere -->
			<span class="body-small line-clamp-3 text-pretty wrap-anywhere hyphens-auto">{name}</span>
		</div>
		{#if row !== 'middle'}
			<span
				class={[
					'absolute left-1/2 z-10 -translate-x-1/2',
					row === 'parents' ? 'bottom-0 translate-y-1/2' : 'top-0 -translate-y-1/2'
				]}
			>
				<ActionButton
					kind={item.link ? 'disconnect' : 'connect'}
					size="medium"
					data-connect
					aria-label="{item.link ? 'Disconnect' : 'Connect'} {name} as {row === 'parents'
						? 'parent'
						: 'child'}"
					title={item.link ? 'Disconnect' : `Connect as ${row === 'parents' ? 'parent' : 'child'}`}
					tabindex={focusable}
					onclick={() => toggleConnection(row, item)}
				/>
			</span>
		{/if}
		{#if canDrag}
			<span class="absolute bottom-0 left-1/2 z-10 -translate-x-1/2 translate-y-1/2">
				<ActionButton
					kind="reorder"
					size="medium"
					class={['touch-none', isLifted ? 'cursor-grabbing' : 'cursor-grab']}
					data-reorder-handle
					aria-label="Re-order {name}, use the arrow keys left and right"
					title="Drag to re-order"
					tabindex={focusable}
					onkeydown={(event) => {
						const delta = { ArrowLeft: -1, ArrowRight: 2 }[event.key];
						if (delta === undefined) return;
						event.preventDefault();
						if (!reorder(row, index, index + delta)) return;
						scrollTo(row, index + Math.sign(delta));
						// the keyed tiles move in the document, which may drop the focus:
						const handle = event.currentTarget;
						tick().then(() => handle.focus());
					}}
				/>
			</span>
		{/if}
	</div>
{/snippet}

{#snippet carousel(row: Row, label: string)}
	{@const items = rowItems[row]}
	{@const center = centers[row].target}
	<div class="flex items-center gap-2">
		<button
			type="button"
			class="btn btn-circle btn-text btn-sm shrink-0"
			aria-label="Previous {label}"
			disabled={center <= 0}
			onclick={() => step(row, -1)}
		>
			<Icon icon="tabler:chevron-left" class="size-5" />
		</button>
		<div
			class="relative h-32 flex-1 touch-pan-y select-none"
			role="list"
			aria-label={label}
			bind:this={tracks[row]}
			{@attach swipe(row)}
		>
			{#each items as item, index (item.id)}
				{@render tile(row, item, index)}
			{/each}
			{#if lifted?.row === row && landingGap !== undefined}
				<span
					class="bg-secondary shadow-outline pointer-events-none absolute -inset-y-2 w-1 -translate-x-1/2 rounded-full shadow-sm"
					style="left: {landingX(row, landingGap)}px; z-index: 240;"
					aria-hidden="true"
				></span>
			{/if}
		</div>
		<button
			type="button"
			class="btn btn-circle btn-text btn-sm shrink-0"
			aria-label="Next {label}"
			disabled={center >= items.length - 1}
			onclick={() => step(row, 1)}
		>
			<Icon icon="tabler:chevron-right" class="size-5" />
		</button>
	</div>
{/snippet}

{#snippet selectorButton(
	pressed: boolean,
	index: number,
	count: number,
	icon: string,
	label: string,
	onclick: () => void
)}
	<button
		type="button"
		class={selectorClasses(pressed, index, count)}
		aria-pressed={pressed}
		aria-label={label}
		title={label}
		{onclick}
	>
		<Icon {icon} class="size-4" />
	</button>
{/snippet}

{#snippet typeSelector(row: OuterRow, types: ConnectableType[])}
	<div
		class="join join-vertical shadow-outline rounded-full shadow-sm"
		role="group"
		aria-label="Shown {row === 'parents' ? 'parent' : 'child'} types"
	>
		{#each types as type, index (type)}
			{@render selectorButton(
				shown(row, type),
				index,
				types.length,
				typeIcons[type],
				`Show ${type} ${row}`,
				() => toggleType(row, type)
			)}
		{/each}
	</div>
{/snippet}

{#snippet connectionSelector(row: OuterRow)}
	{@const options: [ConnectionFilter, string, string][] = [
		['connected', 'fa7-solid:link', `Show connected ${row} only`],
		['all', 'tabler:asterisk', `Show all ${row}`],
		['unconnected', 'fa7-solid:unlink', `Show not connected ${row} only`]
	]}
	<div
		class="join join-vertical shadow-outline rounded-full shadow-sm"
		role="group"
		aria-label="Shown {row === 'parents' ? 'parent' : 'child'} connections"
	>
		{#each options as [value, icon, label], index (value)}
			{@render selectorButton(
				connectionFilter[row] === value,
				index,
				options.length,
				icon,
				label,
				() => (connectionFilter[row] = value)
			)}
		{/each}
	</div>
{/snippet}

{#snippet textFilterButton(row: Row, label: string)}
	{@const active = textFilter[row].trim() !== ''}
	<!-- The field slides out from behind the button over the row -->
	<div
		class="relative"
		bind:this={textFilterFields[row]}
		onfocusout={closeTextFilterOnFocusLeave(row)}
	>
		<!-- Pressed while open or while filtering, like the selector buttons -->
		<button
			type="button"
			class={['relative z-[311]', ...selectorClasses(active || textFilterOpen === row, 0, 1)]}
			aria-label="Filter {label}"
			title="Filter {label}"
			aria-pressed={active}
			aria-expanded={textFilterOpen === row}
			onclick={() => (textFilterOpen = textFilterOpen === row ? undefined : row)}
		>
			<Icon icon="tabler:filter" class="size-4" />
		</button>
		{#if textFilterOpen === row}
			<div
				class="bg-base-100 border-secondary-container shadow-outline absolute top-1/2 left-1/2 z-[310] flex -translate-y-1/2 items-center gap-1 rounded-full border-2 py-1 pr-1 pl-6 shadow-inner"
			>
				<input
					{@attach (input) => input.focus()}
					class="body-small w-40 bg-transparent pl-1 outline-none"
					placeholder="Filter {label}"
					aria-label="Filter text for {label}"
					bind:value={textFilter[row]}
					onkeydown={(event) => {
						if (event.key === 'Escape' || event.key === 'Enter') textFilterOpen = undefined;
					}}
				/>
				<button
					type="button"
					class={['btn btn-circle btn-text btn-xs', !active && 'invisible']}
					aria-label="Clear filter for {label}"
					onclick={() => (textFilter[row] = '')}
				>
					<Icon icon="tabler:x" class="size-3.5" />
				</button>
			</div>
		{/if}
	</div>
{/snippet}

{#snippet rowControls(row: Row, label: string, types: ConnectableType[])}
	<!-- Same height as the carousel rows, so the controls sit centred next to their row -->
	<div class="flex h-32 items-center justify-end gap-2">
		{#if row !== 'middle' && types.length > 1}
			{@render typeSelector(row, types)}
		{/if}
		<div class="flex flex-col items-center gap-2">
			{#if row !== 'middle'}
				{@render connectionSelector(row)}
			{/if}
			{@render textFilterButton(row, label)}
		</div>
	</div>
{/snippet}

{#snippet linkOptions(line: Line)}
	{@const open = openLinkKey === line.key}
	{@const description = `${line.parentName} → ${line.childName}`}
	{@const inherit = line.link.inherit ?? false}
	<div
		class="absolute -translate-x-1/2 -translate-y-1/2"
		style="left: {(line.from.x + line.to.x) / 2}px; top: {(line.from.y + line.to.y) /
			2}px; z-index: {open ? 300 : 200};"
	>
		{#if open}
			<div
				class="bg-base-100 border-secondary-container shadow-outline flex items-center gap-2 rounded-full border-2 py-1 pr-1 pl-3 shadow-inner"
				role="toolbar"
				tabindex="-1"
				aria-label="Connection {description}"
				bind:this={optionsPill}
				onfocusout={closeOptionsOnFocusLeave}
				onkeydown={(event) => {
					if (event.key === 'Escape') {
						hideInheritTooltip();
						openLinkKey = undefined;
					}
				}}
			>
				<Icon icon="tabler:tag" class="text-secondary size-4 shrink-0" />
				<input
					{@attach (input) => input.focus()}
					class="body-small w-28 bg-transparent outline-none"
					placeholder="Label"
					aria-label="Label"
					value={line.link.label ?? ''}
					onchange={(event) =>
						changeLink(line, { label: event.currentTarget.value.trim() || null })}
				/>
				<!-- Hover and keyboard focus show the tooltip; on touch the tap toggles and pins it until tapping elsewhere -->
				<div class="tooltip [--placement:top]" bind:this={inheritTooltip} {@attach initTooltip}>
					<ActionButton
						kind={inherit ? 'inherited' : 'inherit'}
						class="tooltip-toggle"
						aria-pressed={inherit}
						aria-label="Inherit access from {line.parentName}"
						onpointerdown={(event) => (lastPointerType = event.pointerType)}
						onclick={() => toggleInherit(line, inherit)}
					/>
					<span
						class="tooltip-content tooltip-shown:visible tooltip-shown:opacity-100"
						role="tooltip"
					>
						<span
							class="tooltip-body bg-base-300 text-base-content shadow-outline body-small max-w-xs rounded-xl text-pretty shadow"
						>
							{#if inherit}
								{line.childName} inherits access from {line.parentName}: whoever can access {line.parentName}
								can also access {line.childName}. Press to stop inheriting.
							{:else}
								{line.childName} keeps its own access rights. Press to let it inherit access from
								{line.parentName}, so whoever can access {line.parentName} can also access {line.childName}.
							{/if}
						</span>
					</span>
				</div>
			</div>
		{:else}
			<button
				type="button"
				class="btn btn-xs btn-secondary-container text-secondary-container-content shadow-outline-variant max-w-36 gap-1 rounded-full shadow-sm"
				aria-label="Options for connection {description}"
				title={line.link.label ?? 'Connection options'}
				onclick={() => (openLinkKey = line.key)}
			>
				{#if inherit}
					<Icon icon="fmicon:copy-success" class="size-3.5 shrink-0" />
				{/if}
				{#if line.link.label}
					<span class="truncate">{line.link.label}</span>
				{:else}
					<Icon icon="tabler:tag" class="size-3.5 shrink-0" />
				{/if}
			</button>
		{/if}
	</div>
{/snippet}

{#if !ownType || !current}
	<p class="body-small text-base-content/70">Nothing to connect.</p>
{:else}
	<div class="flex gap-3">
		<div class="flex flex-col gap-36 py-2">
			{#if parentTypes.length > 0}
				{@render rowControls('parents', 'parents', parentTypes)}
			{/if}
			{@render rowControls('middle', 'siblings', [])}
			{#if childTypes.length > 0}
				{@render rowControls('children', 'children', childTypes)}
			{/if}
		</div>
		<div class="relative flex min-w-0 flex-1 flex-col gap-36 py-2" bind:this={stack}>
			<svg
				class="pointer-events-none absolute inset-0 size-full overflow-visible"
				aria-hidden="true"
			>
				{#each lines as line (line.key + (line.options ? '' : ':sibling'))}
					<g opacity={line.fade}>
						<path
							d={curve(line)}
							fill="none"
							stroke-linecap="round"
							class={line.options ? 'stroke-secondary' : 'stroke-secondary-container'}
							stroke-width={line.options ? 3 : 2}
							stroke-dasharray={line.options && !line.link.inherit ? '1 7' : undefined}
						/>
						{#if line.options}
							<circle cx={line.from.x} cy={line.from.y} r="4" class="fill-secondary" />
							<circle cx={line.to.x} cy={line.to.y} r="4" class="fill-secondary" />
						{/if}
					</g>
				{/each}
			</svg>
			{#if parentTypes.length > 0}
				{@render carousel('parents', 'Parents')}
			{/if}
			{@render carousel('middle', activeParent ? 'Siblings' : 'Current')}
			{#if childTypes.length > 0}
				{@render carousel('children', 'Children')}
			{/if}
			{#each lines.filter((line) => line.options && line.fade === 1) as line (line.key)}
				{@render linkOptions(line)}
			{/each}
		</div>
	</div>
{/if}
