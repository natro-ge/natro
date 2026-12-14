import { mount } from 'svelte'
import './app.css'
import './theme'
import Dock from './Dock.svelte'

mount(Dock, { target: document.getElementById('app')! })
