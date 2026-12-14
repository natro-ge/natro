<script lang="ts" module>
  export type OpenGroup = { title: string; items: { title: string; detail: string; alert?: boolean }[] }
</script>

<script lang="ts">
  // "What's open", beside the chat: the groups whats_open finds (server/natro_agent/open_items.py), asked
  // for each time the chat opens and when an answer comes in. Waiting on you is blue: the one colour of
  // the look, kept for what needs him.
  // The same panel shows Money and Gym (server/natro_agent/panels.py) in the column on the chat's other side
  // (inline: placed by that column). There, alert marks what needs him, in the same blue. Gym brings heat: its
  // muscle heat map (GymHeat.svelte) takes the place of the groups, and the summary, a line on the week, goes under.
  import GymHeat, { type Heat } from './GymHeat.svelte'
  let {
    summary,
    groups,
    open,
    title = "What's open",
    inline = false,
    counted = true,
    heat = null,
  }: {
    summary: string
    groups: OpenGroup[]
    open: boolean
    title?: string
    inline?: boolean
    counted?: boolean
    heat?: Heat | null
  } = $props()

  const MOST = 4 // lines a group shows here
  let count = $derived(groups.reduce((sum, group) => sum + group.items.length, 0))
</script>

<aside class="panel" class:open class:inline data-hit={open || undefined} aria-label={title}>
  <header>
    <h2>{title}</h2>
    {#if counted && count}<span class="count">{count}</span>{/if}
  </header>
  {#if heat}
    <GymHeat {heat} />
    {#if summary}<p class="none">{summary}</p>{/if}
  {:else if !groups.length}
    <p class="none">{summary || 'Nothing open.'}</p>
  {:else if !counted && summary}
    <p class="lead">{summary}</p>
  {/if}
  {#each heat ? [] : groups as group (group.title)}
    {@const waiting = group.title === 'Waiting on you'}
    <h3>{group.title}</h3>
    {#each group.items.slice(0, MOST) as item, i (i)}
      <div class="item" class:waiting={waiting || item.alert} class:working={group.title === 'Working'}>
        <span class="dot" aria-hidden="true"></span>
        <div class="words">
          <span class="title">{item.title}</span>
          {#if item.detail}<span class="detail">{item.detail}</span>{/if}
        </div>
      </div>
    {/each}
    {#if group.items.length > MOST}
      <span class="more">and {group.items.length - MOST} more</span>
    {/if}
  {/each}
</aside>

<style>
  /* Beside the chat's column, its bottom level with the box. Hidden where the screen is too narrow. */
  .panel {
    position: fixed;
    bottom: 24px;
    left: calc(50% + 392px);
    width: 300px;
    max-height: min(70%, 820px);
    overflow-y: auto;
    scrollbar-width: none;
    box-sizing: border-box;
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    background: var(--glass-dense);
    backdrop-filter: var(--frost);
    border: 1px solid var(--border);
    border-radius: 14px;
    box-shadow: var(--shadow);
    opacity: 0;
    transform: translateY(24px);
    pointer-events: none;
    transition:
      opacity 180ms ease-in,
      transform 260ms var(--out);
  }
  .panel.open {
    opacity: 1;
    transform: none;
    pointer-events: auto;
    transition:
      opacity 240ms ease-out 360ms,
      transform 520ms var(--spring) 320ms;
  }
  .panel.inline {
    position: static;
    width: auto;
    max-height: none;
    overflow: visible;
  }
  .lead {
    margin: 0;
    font-family: var(--display);
    font-size: 15px;
    font-weight: 700;
  }
  @media (max-width: 1420px) {
    .panel {
      display: none;
    }
  }
  header {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
  }
  h2 {
    margin: 0;
    font-family: var(--display);
    font-size: 18px;
    font-weight: 700;
  }
  .count,
  .none,
  .more {
    font-size: 12px;
    color: var(--text-dim);
  }
  .none {
    margin: 0;
    font-size: 13px;
    line-height: 1.4;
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
  }
  .item.waiting {
    border-color: transparent;
    background: var(--wash);
  }
  .dot {
    flex: none;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #9aa0a8;
  }
  .waiting .dot {
    background: var(--signal);
  }
  .working .dot {
    background: var(--text);
  }
  .words {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .title {
    font-size: 13px;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .detail {
    font-size: 12px;
    color: var(--text-dim);
  }
  .waiting .detail {
    color: var(--signal);
  }
</style>
