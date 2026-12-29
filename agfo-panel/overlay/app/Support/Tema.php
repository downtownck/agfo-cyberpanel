<?php

namespace App\Support;

/** Panel temalari. Renkler public/css/agfo/theme.css icinde; secim tarayicida (localStorage) durur. */
class Tema
{
    /** @var array<string, array{0: string, 1: string}> anahtar => [ad, ornek renk] */
    public const LISTE = [
        'agfo' => ['AGFO', 'linear-gradient(135deg, #17205c 50%, #d6246a 50%)'],
        'sade' => ['Sade', 'linear-gradient(135deg, #ffffff 50%, #1d56c4 50%)'],
        'okyanus' => ['Okyanus', 'linear-gradient(135deg, #0b2f45 50%, #0a8796 50%)'],
        'orman' => ['Orman', 'linear-gradient(135deg, #143524 50%, #a14a0b 50%)'],
        'grafit' => ['Grafit', 'linear-gradient(135deg, #1f242c 50%, #b0440c 50%)'],
    ];

    /** Sayfa cizilmeden uygulanir; sayfa gecislerinde yeniden yazilir. */
    public static function script(): string
    {
        return '<script>(function(){var L='.json_encode(array_keys(self::LISTE)).',d=document;'
            .'window.agfoTema=function(t){try{if(t)localStorage.setItem("agfo_tema",t);t=localStorage.getItem("agfo_tema")}catch(e){}'
            .'t=L.indexOf(t)<0?"agfo":t;d.documentElement.dataset.tema=t;return t};agfoTema();'
            .'d.addEventListener("livewire:navigated",function(){agfoTema()});'
            .'window.addEventListener("storage",function(e){if(e.key==="agfo_tema")agfoTema()})})();</script>';
    }
}
