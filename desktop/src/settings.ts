import { mount } from 'svelte'
import './app.css'
import './theme'
import './settings.css'
import Settings from './Settings.svelte'

mount(Settings, { target: document.getElementById('app')! })
