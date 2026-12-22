<script lang="ts">
	import { onDestroy } from 'svelte';

	// 'live' is only used by photo: camera preview running, waiting for the shutter
	type Status = 'idle' | 'requesting' | 'live' | 'recording' | 'paused' | 'review' | 'error';

	let { kind }: { kind: 'audio' | 'video' | 'photo' } = $props();

	const mimeTypeCandidates = {
		video: ['video/webm;codecs=vp9,opus', 'video/webm;codecs=vp8,opus', 'video/webm', 'video/mp4'],
		audio: ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/webm', 'audio/mp4']
	};

	let status: Status = $state('idle');
	let errorMessage = $state('');
	let stream: MediaStream | undefined = $state();
	let resultUrl: string | undefined = $state();
	let resultFile: File | undefined = $state();
	let elapsedMilliseconds = $state(0);
	let facingMode: 'user' | 'environment' = $state('user');
	let flash = $state(false);

	let recorder: MediaRecorder | undefined;
	let chunks: Blob[] = [];
	let timer: ReturnType<typeof setInterval> | undefined;
	let audioContext: AudioContext | undefined;
	let animationFrame: number | undefined;
	let videoElement: HTMLVideoElement | undefined;
	let discardOnStop = false;

	const devices = $derived<PermissionName[]>(
		kind === 'audio' ? ['microphone'] : kind === 'photo' ? ['camera'] : ['camera', 'microphone']
	);
	const device = $derived(devices.join(' and '));
	const elapsed = $derived.by(() => {
		const seconds = Math.floor(elapsedMilliseconds / 1000);
		return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
	});

	// Stored permission states, to tell a remembered "Block" apart from a denial without prompt.
	// Firefox doesn't support querying camera/microphone, so unknown states are skipped.
	const deniedDevices = async () => {
		const states = await Promise.all(
			devices.map((name) =>
				navigator.permissions
					?.query({ name })
					.then((result) => (result.state === 'denied' ? name : undefined))
					.catch(() => undefined)
			)
		);
		return states.filter(Boolean);
	};

	const errorText = async (error: unknown) => {
		if (!window.isSecureContext) return `The ${device} requires HTTPS or localhost.`;
		if (error instanceof DOMException) {
			if (error.name === 'NotAllowedError') {
				const denied = await deniedDevices();
				if (denied.length > 0)
					return `Access to the ${denied.join(' and ')} is blocked for this site. Allow it via the site settings (icon left of the address bar) and try again.`;
				if (window.self !== window.top)
					return `The ${device} is not available in this embedded page. The embedding page needs allow="camera; microphone" on its iframe.`;
				return `The browser denied the ${device} without asking. Possible causes: the prompt was dismissed too often, an embedded browser (e.g. VS Code) that doesn't support it, or the operating system's privacy settings block the browser.`;
			}
			if (error.name === 'NotFoundError') return `No ${device} found.`;
			if (error.name === 'NotReadableError')
				return `The ${device} is in use by another application.`;
		}
		return error instanceof Error ? error.message : `Accessing the ${device} failed.`;
	};

	const stopStream = () => {
		stream?.getTracks().forEach((track) => track.stop());
		stream = undefined;
		if (animationFrame) cancelAnimationFrame(animationFrame);
		animationFrame = undefined;
		audioContext?.close();
		audioContext = undefined;
		clearInterval(timer);
		timer = undefined;
	};

	const resetResult = () => {
		if (resultUrl) URL.revokeObjectURL(resultUrl);
		resultUrl = undefined;
		resultFile = undefined;
		elapsedMilliseconds = 0;
	};

	const setResult = (file: File) => {
		resetResult();
		resultFile = file;
		resultUrl = URL.createObjectURL(file);
		status = 'review';
	};

	const startRecorder = (mediaStream: MediaStream, recordingKind: 'audio' | 'video') => {
		const mimeType = mimeTypeCandidates[recordingKind].find((type) =>
			MediaRecorder.isTypeSupported(type)
		);
		// No supported candidate: let the browser pick its default for this stream
		recorder = new MediaRecorder(mediaStream, mimeType ? { mimeType } : undefined);
		chunks = [];
		discardOnStop = false;
		recorder.ondataavailable = (event) => {
			if (event.data.size > 0) chunks.push(event.data);
		};
		recorder.onstop = () => {
			stopStream();
			if (discardOnStop) {
				status = 'idle';
				return;
			}
			const type = recorder?.mimeType || chunks[0]?.type || '';
			const extension = type.includes('mp4') ? 'mp4' : type.includes('ogg') ? 'ogg' : 'webm';
			setResult(new File(chunks, `${kind}-${new Date().toISOString()}.${extension}`, { type }));
		};
		recorder.start(1000);
		timer = setInterval(() => {
			if (status === 'recording') elapsedMilliseconds += 250;
		}, 250);
		status = 'recording';
	};

	const start = async () => {
		stopStream();
		resetResult();
		errorMessage = '';
		status = 'requesting';
		try {
			if (!navigator.mediaDevices?.getUserMedia)
				throw new Error(`The ${device} is not supported in this browser.`);
			stream = await navigator.mediaDevices.getUserMedia({
				audio: kind !== 'photo',
				video:
					kind === 'audio'
						? false
						: kind === 'photo'
							? { facingMode, width: { ideal: 1920 }, height: { ideal: 1080 } }
							: { facingMode }
			});
			if (kind === 'photo') status = 'live';
			else startRecorder(stream, kind);
		} catch (error) {
			stopStream();
			errorMessage = await errorText(error);
			status = 'error';
		}
	};

	const switchCamera = () => {
		facingMode = facingMode === 'user' ? 'environment' : 'user';
		if (status === 'live') start();
	};

	const takePhoto = () => {
		if (!videoElement) return;
		const canvas = document.createElement('canvas');
		canvas.width = videoElement.videoWidth;
		canvas.height = videoElement.videoHeight;
		canvas.getContext('2d')?.drawImage(videoElement, 0, 0, canvas.width, canvas.height);
		flash = true;
		setTimeout(() => (flash = false), 150);
		canvas.toBlob(
			(blob) => {
				if (!blob) return;
				stopStream();
				setResult(
					new File([blob], `photo-${new Date().toISOString()}.jpg`, { type: 'image/jpeg' })
				);
			},
			'image/jpeg',
			0.9
		);
	};

	const togglePause = () => {
		if (!recorder) return;
		if (recorder.state === 'recording') {
			recorder.pause();
			status = 'paused';
		} else if (recorder.state === 'paused') {
			recorder.resume();
			status = 'recording';
		}
	};

	const stop = () => {
		if (recorder && recorder.state !== 'inactive') recorder.stop();
	};

	const cancel = () => {
		discardOnStop = true;
		if (recorder && recorder.state !== 'inactive') recorder.stop();
		else {
			stopStream();
			status = 'idle';
		}
		resetResult();
	};

	// Live preview of the camera stream:
	const attachStream = (node: HTMLVideoElement) => {
		videoElement = node;
		node.srcObject = stream ?? null;
		return () => (videoElement = undefined);
	};

	// Live waveform of the microphone input, drawn in the canvas' current text color:
	const attachWaveform = (canvas: HTMLCanvasElement) => {
		if (!stream) return;
		audioContext = new AudioContext();
		const analyser = audioContext.createAnalyser();
		analyser.fftSize = 2048;
		audioContext.createMediaStreamSource(stream).connect(analyser);
		const samples = new Uint8Array(analyser.fftSize);
		const context = canvas.getContext('2d');
		const draw = () => {
			if (!context) return;
			analyser.getByteTimeDomainData(samples);
			const { width, height } = canvas;
			context.clearRect(0, 0, width, height);
			context.lineWidth = 2;
			context.strokeStyle = getComputedStyle(canvas).color;
			context.beginPath();
			samples.forEach((sample, index) => {
				const x = (index / samples.length) * width;
				const y = (sample / 255) * height;
				if (index === 0) context.moveTo(x, y);
				else context.lineTo(x, y);
			});
			context.stroke();
			animationFrame = requestAnimationFrame(draw);
		};
		draw();
		return () => {
			if (animationFrame) cancelAnimationFrame(animationFrame);
		};
	};

	const idleIcon = {
		audio: 'icon-[tabler--microphone]',
		video: 'icon-[tabler--video]',
		photo: 'icon-[tabler--camera]'
	};
	const fallback = {
		audio: {
			accept: 'audio/*',
			capture: 'user',
			text: 'Or open the recorder app / pick an audio file'
		},
		video: {
			accept: 'video/*',
			capture: 'environment',
			text: 'Or open the camera app / pick a video'
		},
		photo: {
			accept: 'image/*',
			capture: 'environment',
			text: 'Or open the camera app / pick an image'
		}
	} as const;

	onDestroy(() => {
		discardOnStop = true;
		if (recorder && recorder.state !== 'inactive') recorder.stop();
		stopStream();
		resetResult();
	});
</script>

{#snippet switchCameraButton()}
	<button
		type="button"
		class="btn btn-secondary-container btn-gradient shadow-base-shadow btn-circle shadow-sm"
		aria-label="Switch camera"
		title="Switch front / rear camera"
		onclick={switchCamera}
	>
		<span class="icon-[tabler--camera-rotate] size-5"></span>
	</button>
{/snippet}

<div class="bg-base-200 flex flex-col gap-3 rounded-2xl p-4">
	<!-- Stage: live preview, waveform or result -->
	{#if kind !== 'audio'}
		<div
			class="bg-base-150 shadow-base-shadow relative aspect-video overflow-hidden rounded-xl shadow-inner"
		>
			{#if status === 'review' && resultUrl}
				{#if kind === 'photo'}
					<img src={resultUrl} alt="Captured" class="size-full object-contain" />
				{:else}
					<!-- svelte-ignore a11y_media_has_caption -->
					<video src={resultUrl} controls playsinline class="size-full object-contain"></video>
				{/if}
			{:else if stream}
				<video
					{@attach attachStream}
					autoplay
					muted
					playsinline
					class="size-full object-cover"
					class:-scale-x-100={facingMode === 'user'}
				></video>
			{:else}
				<div class="text-base-content/50 flex size-full items-center justify-center">
					<span class="{idleIcon[kind]} size-12"></span>
				</div>
			{/if}
			{#if status === 'recording' || status === 'paused'}
				<span class="badge badge-info absolute top-2 left-2 gap-1 rounded-full">
					<span class="size-2 rounded-full bg-current" class:animate-pulse={status === 'recording'}
					></span>
					{status === 'paused' ? 'Paused' : 'Recording'} · {elapsed}
				</span>
			{/if}
			{#if flash}
				<div class="pointer-events-none absolute inset-0 bg-white/80"></div>
			{/if}
		</div>
	{:else if status === 'review' && resultUrl}
		<audio src={resultUrl} controls class="bg-base-150 text-base-content w-full"></audio>
	{:else}
		<div
			class="bg-base-150 shadow-base-shadow flex h-20 items-center gap-3 rounded-xl px-3 shadow-inner"
		>
			{#if stream}
				<canvas
					{@attach attachWaveform}
					width="600"
					height="80"
					class="text-primary h-full min-w-0 grow"
				></canvas>
			{:else}
				<span class="icon-[tabler--wave-sine] text-base-content/50 size-8 grow"></span>
			{/if}
			<span class="font-mono text-sm tabular-nums" class:text-secondary={status === 'recording'}
				>{elapsed}</span
			>
		</div>
	{/if}

	<!-- Controls -->
	<div class="@container/controls flex flex-wrap items-center justify-center gap-2">
		<button
			type="button"
			class="btn btn-circle btn-secondary-container btn-gradient shadow-base-shadow shadow-sm"
			class:invisible={status !== 'live'}
			aria-label="Close camera"
			onclick={cancel}
		>
			<span class="icon-[tabler--x] size-5"></span>
		</button>
		{#if status === 'live'}
			<button
				type="button"
				class="btn btn-circle btn-primary-container btn-gradient shadow-base-shadow shadow-sm"
				aria-label="Take photo"
				onclick={takePhoto}
			>
				<span class="icon-[tabler--camera-filled] size-6"></span>
			</button>
			{@render switchCameraButton()}
		{:else if status === 'recording' || status === 'paused'}
			<button
				type="button"
				class="btn btn-circle btn-gradient btn-error-container shadow-base-shadow shadow-sm"
				aria-label="Discard"
				onclick={cancel}
			>
				<span class="icon-[tabler--trash] size-5"></span>
			</button>
			<button
				type="button"
				class="btn btn-circle btn-gradient btn-primary-container shadow-base-shadow shadow-sm"
				aria-label="Stop recording"
				onclick={stop}
			>
				<span class="icon-[tabler--player-stop-filled] size-6"></span>
			</button>
			<button
				type="button"
				class="btn btn-circle btn-gradient btn-secondary-container shadow-base-shadow shadow-sm"
				aria-label={status === 'paused' ? 'Resume' : 'Pause'}
				onclick={togglePause}
			>
				<span
					class="{status === 'paused'
						? 'icon-[tabler--player-play]'
						: 'icon-[tabler--player-pause]'} size-5"
				></span>
			</button>
		{:else if status === 'review'}
			<button
				type="button"
				class="btn btn-gradient btn-error-container btn-sm sm:btn-md shadow-outline @max-xs/controls:btn-circle shadow-sm @sm/controls:rounded-full"
				onclick={cancel}
			>
				<span class="icon-[tabler--trash] size-5"></span>
				<span class="hidden @sm/controls:inline">Discard</span>
			</button>
			<button
				type="button"
				class="btn btn-gradient btn-secondary-container btn-sm sm:btn-md shadow-outline @max-xs/controls:btn-circle shadow-sm @sm/controls:rounded-full"
				onclick={start}
			>
				<span class="icon-[tabler--refresh] size-5"></span>
				<span class="hidden @sm/controls:inline"
					>{kind === 'photo' ? 'Retake' : 'Record again'}</span
				>
			</button>
			<button
				type="button"
				class="btn btn-primary-container btn-gradient btn-sm sm:btn-md shadow-outline @max-xs/controls:btn-circle shadow-sm @sm/controls:rounded-full"
				// disabled
				title="Demonstration only"
			>
				<span class="icon-[tabler--send-2] size-5"></span>
				<span class="hidden @sm/controls:inline">Send</span>
			</button>
		{:else}
			<button
				type="button"
				class="btn btn-gradient btn-primary-container shadow-base-shadow btn-circle shadow-sm"
				aria-label={kind === 'photo' ? 'Open camera' : 'Start recording'}
				disabled={status === 'requesting'}
				onclick={start}
			>
				{#if status === 'requesting'}
					<span class="loading loading-spinner"></span>
				{:else}
					<span class="{idleIcon[kind]} size-6"></span>
				{/if}
			</button>
			{#if kind !== 'audio'}
				{@render switchCameraButton()}
			{/if}
		{/if}
	</div>

	{#if status === 'idle'}
		<!-- Fallback for mobile: native capture opens the device's camera / recorder app -->
		<label class="link link-primary self-center text-sm">
			{fallback[kind].text}
			<input
				type="file"
				class="hidden"
				accept={fallback[kind].accept}
				capture={fallback[kind].capture}
				onchange={(event) => {
					const file = event.currentTarget.files?.[0];
					if (!file) return;
					stopStream();
					setResult(file);
					event.currentTarget.value = '';
				}}
			/>
		</label>
	{:else if status === 'review' && resultFile}
		<p class="text-base-content/60 text-xs">
			{resultFile.name} · {(resultFile.size / 1024 / 1024).toFixed(2)} MB
		</p>
	{:else if status === 'error'}
		<div class="alert alert-soft alert-error text-sm" role="alert">
			<span class="icon-[tabler--alert-triangle] size-5 shrink-0"></span>
			{errorMessage}
		</div>
	{/if}
</div>

<style>
	audio::-webkit-media-controls-panel {
		background-color: var(--color-base-150);
	}
	audio::-webkit-media-controls-current-time-display,
	audio::-webkit-media-controls-time-remaining-display {
		color: var(--color-base-content);
	}
</style>
