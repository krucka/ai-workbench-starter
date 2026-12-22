// Generic geometric SVG plates for the 2D neural atlas. All paths are local and domain-agnostic.
(function (root) {
  'use strict';

  function plate(key) {
    const color = (c) => (c ? 'var(--' + c + ')' : 'none');
    const path = (d, fill, stroke = 'edge', w = 1, extra = '') =>
      '<path d="' + d + '" fill="' + color(fill) + '" stroke="' + color(stroke) +
      '" stroke-width="' + w + '" ' + extra + '/>';
    const dot = (x, y, r, fill, stroke, w = 1) =>
      '<circle cx="' + x + '" cy="' + y + '" r="' + r + '" fill="' + color(fill) +
      '" stroke="' + color(stroke) + '" stroke-width="' + w + '"/>';
    const group = (matrix, body) => '<g transform="' + matrix + '">' + body + '</g>';
    const repeat = (n, draw) => Array.from({ length: n }, (_, i) => draw(i)).join('');
    const sheet = (w, h, fill = 'paper') =>
      path('M0 ' + h + 'h' + w + 'V0l2 2v' + h + 'H2Z', 'side') +
      path('M0 0h' + w + 'v' + h + 'H0Z', fill);
    const board = () =>
      group(
        'matrix(1 .28 -.88 .76 61 13)',
        path('M0 0H91V61H0Z', 'paper', 'rule') +
          repeat(8, (i) => path('M' + (i * 11 + 7) + ' 0v61', null, 'rule', 0.6)) +
          repeat(5, (i) => path('M0 ' + (i * 11 + 8) + 'h91', null, 'rule', 0.6))
      );

    function model() {
      // Layered git-backed structured records
      const card = (x, y, fill, accent) =>
        group(
          'translate(' + x + ' ' + y + ')',
          path('M0 18L44 4L88 18L44 32Z', fill, accent, 1.3) +
            path('M14 18L44 9L74 18', null, accent, 0.9, 'stroke-dasharray="3 3"')
        );
      return (
        board() +
        card(36, 56, 'side', 'edge') +
        card(36, 38, 'ta', 'a') +
        card(36, 20, 'paper', 'a') +
        dot(80, 38, 4.2, 'a', 'paper', 1.4) +
        dot(56, 46, 3.2, 'b', 'paper', 1.2) +
        dot(104, 46, 3.2, 'a', 'paper', 1.2)
      );
    }

    function graph() {
      const sets = [
        [37, 41, [[15, 32], [35, 17], [54, 25]]],
        [56, 79, [[21, 64], [35, 84], [65, 98]]],
        [100, 24, [[78, 10], [113, 8], [131, 26]]],
        [123, 57, [[145, 41], [147, 72], [124, 86]]],
        [94, 83, [[82, 94], [109, 99]]],
      ];
      let links = path(
        'M37 41L56 79L94 83L123 57L100 24L54 25M21 64L37 41M124 86L94 83M131 26L145 41',
        null, 'edge', 1.05, 'stroke-dasharray="3 4"'
      );
      let nodes = '';
      sets.forEach(([x, y, leaves], i) => {
        const accent = i === 2 || i === 4 ? 'b' : 'a';
        links += path('M79 52L' + x + ' ' + y, null, accent, 2.2);
        leaves.forEach(([u, v], j) => {
          links += path('M' + x + ' ' + y + 'L' + u + ' ' + v, null, accent, 1.3);
          nodes += dot(u, v, 3.6, j === 0 ? accent : 'paper', accent, 1.5);
        });
        nodes += dot(x, y, 7, 'paper', accent, 2) + dot(x, y, 3.4, accent);
      });
      return (
        board() + links + nodes +
        dot(79, 52, 17, 'ta', 'a', 1) +
        dot(79, 52, 12.8, 'a', 'paper', 2) +
        path('M73 48L79 45L85 48V55L79 59L73 55ZM73 48L79 52L85 48M79 52V59', null, 'paper', 1.4)
      );
    }

    function evidence() {
      return (
        group(
          'matrix(.93 -.22 .16 .89 14 26)',
          sheet(68, 74, 'ta') +
            path('M8 12H58M8 24H48M8 36H56M8 48H42', null, 'a', 1.5)
        ) +
        group(
          'matrix(.98 .2 -.28 .88 74 8)',
          sheet(74, 76) +
            path('M10 14H48', null, 'b', 3.6) +
            path('M10 26H62M10 34H58M10 42H50M10 54H60M10 62H46', null, 'edge', 1.4)
        ) +
        group(
          'matrix(1 .08 -.16 .9 38 40)',
          sheet(78, 58) +
            path('M7 7H71V44H7Z', 'tb', 'b') +
            dot(25, 22, 5.5, 'b') +
            path('M14 42L34 22L48 34L58 24L71 39V44H14Z', 'ta', 'a', 1.1) +
            path('M9 51H36', null, 'edge', 1.2)
        )
      );
    }

    function index() {
      function cloud(x, y, n, c) {
        return repeat(n, (i) => {
          const t = i * 2.39996, r = 4.1 * Math.sqrt(i);
          return dot((x + Math.cos(t) * r).toFixed(1), (y + Math.sin(t) * r * 0.8).toFixed(1), i % 3 ? 1.75 : 2.1, c);
        });
      }
      return (
        board() +
        cloud(37, 55, 24, 'a') +
        cloud(70, 24, 20, 'b') +
        cloud(79, 81, 20, 'a') +
        cloud(131, 34, 16, 'b') +
        path('M110 71L142 95', null, 'ink', 9) +
        path('M116 76L142 95', null, 'b', 6) +
        dot(91, 56, 28, 'side', 'ink', 1.2) +
        dot(91, 54, 28, 'paper', 'ink', 1.3) +
        dot(91, 54, 24, 'tb', 'b', 1.5) +
        path('M75 61L84 47L99 54L101 42M84 47L88 65L99 54L109 62', null, 'b', 1.3) +
        [[75, 61], [84, 47], [99, 54], [101, 42], [88, 65], [109, 62]]
          .map(([x, y], i) => dot(x, y, i === 2 ? 4.8 : 3.2, 'b', 'paper', 1)).join('')
      );
    }

    function ask() {
      const citation = (x, y, tone) =>
        group('translate(' + x + ' ' + y + ')', sheet(28, 21) + path('M5 5h9', null, tone, 2.6) + path('M5 11h18M5 15h13', null, 'edge', 1));
      return (
        group(
          'matrix(1 .19 -.29 .9 37 5)',
          sheet(78, 92) +
            path('M9 9H68V27H9Z', 'ta', null) +
            path('M15 15h33M15 21h24', null, 'a', 2.3) +
            path('M10 38h45M10 44h35M10 50h42M10 64h42M10 70h38M10 76h27', null, 'edge', 1.7) +
            dot(64, 43, 4, 'a') + dot(64, 69, 4, 'b') +
            path('M64 43H85L99 8h11', null, 'a', 1.4) +
            path('M64 69H94L110 54H122', null, 'b', 1.4)
        ) +
        citation(122, 22, 'a') + citation(122, 71, 'b') +
        dot(31, 74, 17, 'ta', 'a', 1.4) + dot(31, 74, 13, 'a') +
        path('M24 74l5 5 9-11', null, 'paper', 2.7)
      );
    }

    function plan() {
      return (
        board() +
        path('M24 78Q58 28 96 54T142 24', null, 'edge', 1.8, 'stroke-dasharray="4 4"') +
        path('M24 78Q58 28 96 54', null, 'a', 2.4) +
        dot(24, 78, 6.5, 'a', 'paper', 2) +
        dot(61, 46, 6.5, 'a', 'paper', 2) +
        dot(96, 54, 7.5, 'b', 'paper', 2) +
        dot(142, 24, 6.5, 'paper', 'edge', 1.8)
      );
    }

    const plates = { model, graph, evidence, index, ask, plan };
    return (plates[key] || graph)();
  }

  root.NeuralArt = { plate };
})(typeof globalThis !== 'undefined' ? globalThis : window);
