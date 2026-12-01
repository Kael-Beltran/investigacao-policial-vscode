document.addEventListener("DOMContentLoaded", function () {
  const nascimento = document.getElementById("nascimento");
  const cpf = document.getElementById("cpf");

  if (nascimento) {
    const hoje = new Date();
    const dataMaxima = new Date(
      hoje.getFullYear() - 120,
      hoje.getMonth(),
      hoje.getDate()
    );

    const formatarData = (data) => {
      const ano = data.getFullYear();
      const mes = String(data.getMonth() + 1).padStart(2, "0");
      const dia = String(data.getDate()).padStart(2, "0");
      return `${ano}-${mes}-${dia}`;
    };

    nascimento.max = formatarData(hoje);
    nascimento.min = formatarData(dataMaxima);
  }

  if (cpf) {
    cpf.addEventListener("input", function () {
      let valor = cpf.value.replace(/\D/g, "").slice(0, 11);

      valor = valor.replace(
        /^(\d{3})(\d)/,
        "$1.$2"
      );

      valor = valor.replace(
        /^(\d{3})\.(\d{3})(\d)/,
        "$1.$2.$3"
      );

      valor = valor.replace(
        /^(\d{3})\.(\d{3})\.(\d{3})(\d{1,2})$/,
        "$1.$2.$3-$4"
      );

      cpf.value = valor;
    });
  }
});

/* Botão "×" das mensagens (antes era onclick direto no HTML). */
document.addEventListener("click", function (event) {
  var botao = event.target.closest("[data-fechar-mensagem]");
  if (botao) botao.parentElement.remove();
});
