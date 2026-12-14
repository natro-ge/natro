<script lang="ts" module>
  export type HeatMuscle = {
    label: string
    sets: number
    low: number
    high: number
    state: 'none' | 'under_low' | 'under_high' | 'in' | 'over'
    days: number | null
  }
  export type Heat = {
    muscles: Record<string, HeatMuscle>
    lookout: { muscle: string; title: string; detail: string }[]
    week: string
    detail: Record<string, { exercises: { name: string; sets: number; day: string }[]; weeks: number[] }>
  }
</script>

<script lang="ts">
  // The Gym panel's muscle heat map (server/natro_agent/gym_heat.py): hard sets in the last 7 days against each
  // muscle's weekly target, in the red he picked (light and dark). A tap on a muscle, or on one to look out for,
  // shows its detail in place of the list; a tap on it again, or on Close, goes back.
  import { FIGURES, VIEW_BOX } from './body'

  let { heat }: { heat: Heat } = $props()
  let picked: string | null = $state(null)

  const uid = Math.random().toString(36).slice(2, 8) // clip ids, unique per panel
  const STATES = [
    ['none', 'None'],
    ['under_low', 'Under'],
    ['in', 'In range'],
    ['over', 'Over'],
  ]
  const WORDS: Record<string, string> = {
    none: 'none this week',
    under_low: 'under target',
    under_high: 'nearly there',
    in: 'in range',
    over: 'over target',
  }

  function pick(muscle: string) {
    picked = picked === muscle ? null : muscle
  }
  function n(value: number) {
    return Number.isInteger(value) ? String(value) : value.toFixed(1)
  }

  let shown = $derived(picked && heat.muscles[picked] ? { key: picked, ...heat.muscles[picked], ...heat.detail[picked] } : null)
  // The bars' scale: the target's low end sits at 70% unless a week went past it.
  let tallest = $derived(shown ? Math.max(shown.low / 0.7, ...shown.weeks, 1) : 1)
</script>

<div class="figures">
  {#each ['front', 'back'] as const as side (side)}
    {@const figure = FIGURES[side]}
    <svg viewBox={VIEW_BOX} role="img" aria-label="Muscles worked, {side}">
      <defs>
        {#each figure.muscles as muscle, i (i)}
          {#if muscle.clip}
            <clipPath id="c{uid}{side}{i}">
              <rect x={muscle.clip[0]} y={muscle.clip[1]} width={muscle.clip[2]} height={muscle.clip[3]} />
            </clipPath>
          {/if}
        {/each}
        {#each figure.lines as line, i (i)}
          <clipPath id="l{uid}{side}{i}"><path d={line.d} /></clipPath>
        {/each}
      </defs>
      {#each figure.body as d, i (i)}<path class="body" {d} />{/each}
      {#each figure.muscles as muscle, i (i)}
        {@const state = heat.muscles[muscle.key]?.state ?? 'none'}
        <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
        <path
          class="muscle {state}"
          class:picked={picked === muscle.key}
          d={muscle.d}
          clip-path={muscle.clip ? `url(#c${uid}${side}${i})` : undefined}
          onclick={() => pick(muscle.key)}
        ><title>{heat.muscles[muscle.key]?.label}</title></path>
      {/each}
      {#each figure.lines as line, i (i)}
        <line class="cut" x1={line.x1} x2={line.x2} y1={line.y} y2={line.y} clip-path="url(#l{uid}{side}{i})" />
      {/each}
    </svg>
  {/each}
</div>

<div class="legend">
  {#each STATES as [state, words] (state)}
    <span><i class="swatch {state}"></i>{words}</span>
  {/each}
</div>

{#if shown}
  <div class="card">
    <header>
      <span class="name">{shown.label}</span>
      <button class="close" onclick={() => (picked = null)} aria-label="Close">Close</button>
    </header>
    <p class="sets">
      <b>{n(shown.sets)}</b> of {n(shown.low)}–{n(shown.high)} hard sets · {WORDS[shown.state]}
    </p>
    {#if shown.exercises.length}
      {#each shown.exercises as exercise, i (i)}
        <div class="row"><span>{exercise.name}</span><span class="dim">{exercise.sets} {exercise.sets === 1 ? 'set' : 'sets'} · {exercise.day}</span></div>
      {/each}
    {:else}
      <p class="dim">{shown.days == null ? 'Not in your log yet.' : `Last trained ${shown.days} days ago.`}</p>
    {/if}
    <div class="weeks" aria-label="Hard sets a week, the last 4 weeks, against the target's low end">
      <span class="target" style="bottom:calc(18px + {(shown.low / tallest) * 44}px)"></span>
      {#each shown.weeks as value, i (i)}
        <div class="week">
          <div class="bar-space">
            <span class="bar" class:now={i === 3} style="height:{(value / tallest) * 100}%"></span>
          </div>
          <span class="dim">{i === 3 ? 'This wk' : `${3 - i} wk ago`}</span>
        </div>
      {/each}
    </div>
  </div>
{:else if heat.lookout.length}
  <h3>Look out for</h3>
  {#each heat.lookout as item (item.muscle)}
    <button class="item" onclick={() => pick(item.muscle)}>
      <i class="swatch {heat.muscles[item.muscle]?.state ?? 'none'}"></i>
      <span class="words">
        <span class="title">{item.title}</span>
        <span class="detail">{item.detail}</span>
      </span>
    </button>
  {/each}
{/if}

<style>
  /* The red he picked (the heat map board's version 1), light and dark. */
  .figures,
  .legend,
  .card,
  .item {
    --heat-body: #a7aab0;
    --heat-none: #f1e1e1;
    --heat-under-low: #ecc3c3;
    --heat-under-high: #e08b8f;
    --heat-in: #c8232c;
    --heat-over: #7f0b12;
    --heat-edge: #ffffff;
  }
  :global(:root[data-theme='dark']) :is(.figures, .legend, .card, .item) {
    --heat-body: #55585e;
    --heat-none: #6e6466;
    --heat-under-low: #8a4b50;
    --heat-under-high: #b8333b;
    --heat-in: #e5383f;
    --heat-over: #ff7a7a;
    --heat-edge: #3e4146;
  }
  .figures {
    display: flex;
    justify-content: space-between;
  }
  svg {
    width: 50%;
    height: auto;
    aspect-ratio: 644 / 1390;
  }
  .body {
    fill: var(--heat-body);
  }
  .muscle {
    stroke: var(--heat-edge);
    stroke-width: 3;
    cursor: pointer;
    transition: fill 200ms ease-out;
  }
  .muscle:hover {
    filter: brightness(0.92);
  }
  .muscle.picked {
    stroke: var(--text);
    stroke-width: 7;
  }
  .cut {
    stroke: var(--heat-edge);
    stroke-width: 3;
    pointer-events: none;
  }
  .none {
    fill: var(--heat-none);
    background: var(--heat-none);
  }
  .under_low {
    fill: var(--heat-under-low);
    background: var(--heat-under-low);
  }
  .under_high {
    fill: var(--heat-under-high);
    background: var(--heat-under-high);
  }
  .in {
    fill: var(--heat-in);
    background: var(--heat-in);
  }
  .over {
    fill: var(--heat-over);
    background: var(--heat-over);
  }
  .legend {
    display: flex;
    justify-content: center;
    gap: 12px;
    font-size: 11px;
    color: var(--text-dim);
  }
  .legend span {
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .swatch {
    flex: none;
    width: 10px;
    height: 10px;
    border-radius: 3px;
  }
  .legend .under_low {
    background: linear-gradient(90deg, var(--heat-under-low) 50%, var(--heat-under-high) 50%);
  }
  h3 {
    margin: 4px 0 0;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--text-dim);
  }
  .item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 9px 11px;
    border-radius: 6px;
    border: 1px solid var(--rule);
    background: none;
    font: inherit;
    color: inherit;
    text-align: left;
    cursor: pointer;
  }
  .item:hover {
    background: var(--wash);
  }
  .words {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .title {
    font-size: 13px;
    font-weight: 600;
  }
  .detail,
  .dim {
    font-size: 12px;
    color: var(--text-dim);
  }
  .card {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 12px;
    border-radius: 8px;
    border: 1px solid var(--rule);
  }
  .card header {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
  }
  .name {
    font-family: var(--display);
    font-size: 15px;
    font-weight: 700;
  }
  .close {
    border: none;
    background: none;
    padding: 0;
    font: inherit;
    font-size: 12px;
    color: var(--text-dim);
    cursor: pointer;
  }
  .close:hover {
    color: var(--text);
  }
  .sets,
  .card p {
    margin: 0;
    font-size: 13px;
  }
  .row {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    font-size: 13px;
  }
  .row span:first-child {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .row .dim {
    flex: none;
  }
  .weeks {
    position: relative;
    display: flex;
    gap: 8px;
    margin-top: 4px;
  }
  .week {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 3px;
  }
  .bar-space {
    position: relative;
    width: 100%;
    height: 44px;
  }
  .week .dim {
    height: 15px;
    font-size: 11px;
  }
  .target {
    position: absolute;
    left: 0;
    right: 0;
    border-top: 1px dashed var(--text-dim);
    opacity: 0.6;
  }
  .bar {
    position: absolute;
    bottom: 0;
    left: 25%;
    right: 25%;
    border-radius: 2px 2px 0 0;
    background: var(--heat-under-high);
  }
  .bar.now {
    background: var(--heat-in);
  }
</style>
