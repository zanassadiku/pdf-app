try {
  var t = localStorage.getItem('theme');
  // Dark by default; light only when the visitor chose it with the toggle.
  document.documentElement.dataset.theme = t === 'light' ? 'light' : 'dark';
} catch (e) { document.documentElement.dataset.theme = 'dark'; /* storage unavailable: still dark */ }
