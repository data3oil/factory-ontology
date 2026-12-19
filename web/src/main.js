import './tokens.css';
import './typography.css';
import { mount } from 'svelte';
import App from './App.svelte';

// 顶栏主题色只读基座令牌 --brand（单一源 tokens.css），不在 HTML 写死色值。
const metaTheme = document.querySelector('meta[name="theme-color"]');
if (metaTheme) {
  const brand = getComputedStyle(document.documentElement).getPropertyValue('--brand').trim();
  if (brand) metaTheme.setAttribute('content', brand);
}

const app = mount(App, {
  target: document.getElementById('app'),
});

export default app;
