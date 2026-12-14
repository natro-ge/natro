import { mount } from 'svelte'
import './app.css'
import './theme'
import Reply from './Reply.svelte'

mount(Reply, { target: document.getElementById('app')! })
