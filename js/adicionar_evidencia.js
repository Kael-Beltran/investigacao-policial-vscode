(function () {
    var tipo = document.getElementById("tipo");
    var caixa = document.getElementById("tipoOutroBox");
    var outro = document.getElementById("tipo_outro");

    function atualizar() {
        var mostrar = tipo.value === "Outro";
        caixa.hidden = !mostrar;
        outro.required = mostrar;
        if (mostrar) { outro.focus(); } else { outro.value = ""; }
    }

    tipo.addEventListener("change", atualizar);
    atualizar();
})();
