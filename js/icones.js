/* Só mostra os ícones depois que a fonte carregou (evita aparecer o texto "settings", "person"...). */
(function (d) {
  if (d.fonts && d.fonts.load) {
    d.fonts.load('18px "Material Icons"', 'home').then(function (f) {
      if (f.length) d.documentElement.classList.add('icons-ok');
    });
  }
})(document);
