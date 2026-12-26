<?php

namespace App\Support;

use Illuminate\Http\Client\Pool;
use Illuminate\Http\Client\Response;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Http;
use RuntimeException;

/** Panelin AI motoru: paneldeki anahtarlarla saglayicilara dogrudan gider. Arada WordPress yoktur. */
class AiClient
{
    /** Metin saglayicilari => OpenAI uyumlu taban adres; '' = kendi bicimi. */
    private const BASES = [
        'openai' => 'https://api.openai.com/v1', 'claude' => '', 'gemini' => '', 'openrouter' => 'https://openrouter.ai/api/v1',
        'deepseek' => 'https://api.deepseek.com', 'groq' => 'https://api.groq.com/openai/v1', 'deepinfra' => 'https://api.deepinfra.com/v1/openai',
        'llama_together' => 'https://api.together.xyz/v1', 'nvidia' => 'https://integrate.api.nvidia.com/v1', 'bedrock' => 'https://bedrock-mantle.%s.api.aws/v1',
        'freellmapi' => '%s', 'minimax' => 'https://api.minimax.io/v1',
    ];

    /** Metin yazmayan modeller listede gosterilmez. */
    private const NOT_TEXT = '~embed|^bria/|deep-research|antigravity|bge-|rerank|whisper|tts|transcri|realtime|audio|speech|orpheus|image|dall-e|flux|diffusion|video|veo-|imagen|lyria|sora|moderation|guard|safety|detector|pii|translate|robotics|computer-use|(^|[-/])live([-.]|$)|:batch$~i';

    /** @return array{0: string, 1: array<string, string>} taban adres ve kimlik basligi */
    private static function link(string $code): array
    {
        $k = AiKeys::keys()[$code] ?? null;
        if (! isset(self::BASES[$code]) || ! $k || $k['secret'] === '') {
            throw new RuntimeException((AiKeys::PROVIDERS[$code] ?? $code).' anahtarı yok.');
        }

        return match ($code) {
            'claude' => ['https://api.anthropic.com/v1', ['x-api-key' => $k['secret'], 'anthropic-version' => '2023-06-01']],
            'gemini' => ['https://generativelanguage.googleapis.com/v1beta', ['x-goog-api-key' => $k['secret']]],
            default => [rtrim(sprintf(self::BASES[$code], $k['addr']), '/'), ['Authorization' => 'Bearer '.$k['secret']]],
        };
    }

    /**
     * Butun saglayicilarin metin modelleri, yenisi ustte. Liste sorgusu ucretsizdir.
     *
     * @return array{models: array<int, array<string, mixed>>, errors: array<string, string>}
     */
    public static function models(bool $fresh = false): array
    {
        if (! $fresh && ($kept = Cache::get('agfo:ai:modeller'))) {
            return $kept;
        }
        $codes = array_values(array_intersect(array_keys(self::BASES), array_keys(AiKeys::keys())));
        $answers = Http::pool(function (Pool $pool) use ($codes): void {
            foreach ($codes as $c) {
                [$base, $auth] = self::link($c);
                $pool->as($c)->timeout(25)->connectTimeout(8)->withHeaders($auth)
                    ->get($base.'/models', ['claude' => ['limit' => 1000], 'gemini' => ['pageSize' => 1000]][$c] ?? []);
            }
        });
        $out = ['models' => [], 'errors' => []];
        foreach ($codes as $c) {
            $r = $answers[$c] ?? null;
            $j = $r instanceof Response && $r->successful() ? $r->json() : null;
            if (! is_array($j)) {
                $out['errors'][AiKeys::PROVIDERS[$c]] = $r instanceof Response ? 'HTTP '.$r->status() : 'yanıt vermedi';

                continue;
            }
            foreach ($j['data'] ?? $j['models'] ?? $j as $m) {
                $id = is_array($m) ? (string) preg_replace('~^models/~', '', (string) ($m['id'] ?? $m['name'] ?? '')) : '';
                $modes = $m['output_modalities'] ?? $m['architecture']['output_modalities'] ?? null;
                if ($id === '' || preg_match(self::NOT_TEXT, $id) || (is_array($modes) && ! in_array('text', $modes, true)) || ($m['available'] ?? true) === false
                    || (isset($m['supportedGenerationMethods']) && ! in_array('generateContent', $m['supportedGenerationMethods'], true))
                    || ($c === 'llama_together' && ! in_array($m['type'] ?? 'chat', ['chat', 'language'], true))) {
                    continue;
                }
                $at = $m['created'] ?? $m['created_at'] ?? 0;
                $free = $c === 'freellmapi' || ($c === 'openrouter' && (float) ($m['pricing']['prompt'] ?? 1) == 0.0 && (float) ($m['pricing']['completion'] ?? 1) == 0.0);
                $out['models'][] = ['p' => $c, 'l' => AiKeys::PROVIDERS[$c], 'm' => $id, 't' => is_numeric($at) ? (int) $at : (int) strtotime((string) $at), 'f' => $free];
            }
        }
        usort($out['models'], fn (array $a, array $b): int => [$b['t'], $a['m']] <=> [$a['t'], $b['m']]);
        Cache::put('agfo:ai:modeller', $out, $out['errors'] ? 300 : 21600);

        return $out;
    }

    /**
     * Tek soru, tek yanit. Otomatik yineleme yoktur; yalniz saglayicinin islemeden geri cevirdigi (400) parametre dusurulur.
     *
     * @param  array<int, array{role: string, content: string}>  $messages
     * @return array{text: string, in: ?int, out: ?int, cost: ?float, cut: bool, effort: string}
     */
    public static function ask(string $code, string $model, array $messages, int $max, string $effort, ?\Closure $tick = null, bool $json = false, int $timeout = 300): array
    {
        [$base, $auth] = self::link($code);
        $thinks = match ($code) {
            'openai' => (bool) preg_match('~^(o\d|gpt-([5-9]|\d\d))~', $model) && ! str_contains($model, 'chat'),
            'openrouter' => true,
            'groq' => str_contains($model, 'gpt-oss'),
            default => false,
        };
        $effort = $thinks && in_array($effort, ['low', 'medium', 'high'], true) ? $effort : '';
        $system = trim(implode("\n\n", array_column(array_filter($messages, fn (array $m): bool => $m['role'] === 'system'), 'content')));
        $turns = array_values(array_filter($messages, fn (array $m): bool => $m['role'] !== 'system'));
        $chat = [...($system !== '' ? [['role' => 'system', 'content' => $system]] : []), ...$turns];
        $json = $json && in_array($code, ['openai', 'openrouter', 'groq', 'deepseek'], true);
        [$url, $body] = match ($code) {
            'openai' => [$base.'/responses', array_filter(['model' => $model, 'instructions' => $system, 'input' => $turns, 'text' => $json ? ['format' => ['type' => 'json_object']] : null, 'max_output_tokens' => $max, 'reasoning' => $effort ? ['effort' => $effort] : null]) + ['store' => false]],
            'claude' => [$base.'/messages', array_filter(['model' => $model, 'max_tokens' => $max, 'system' => $system]) + ['messages' => $turns]],
            'gemini' => [$base.'/models/'.rawurlencode($model).':generateContent', array_filter(['systemInstruction' => $system !== '' ? ['parts' => [['text' => $system]]] : null])
                + ['contents' => array_map(fn (array $m): array => ['role' => $m['role'] === 'user' ? 'user' : 'model', 'parts' => [['text' => $m['content']]]], $turns), 'generationConfig' => ['maxOutputTokens' => $max]]],
            default => [$base.'/chat/completions', array_filter(['model' => $model, 'messages' => $chat, 'max_tokens' => $max,
                'reasoning' => $effort && $code === 'openrouter' ? ['effort' => $effort] : null, 'reasoning_effort' => $code === 'groq' ? $effort : null, 'response_format' => $json ? ['type' => 'json_object'] : null])],
        };
        $send = fn (array $b): Response => Http::withOptions(['allow_redirects' => false] + ($tick ? ['progress' => fn () => $tick()] : []))
            ->connectTimeout(10)->timeout($timeout)->withHeaders($auth)->acceptJson()->post($url, $b);
        $r = $send($body);
        if ($r->status() === 400 && $effort && preg_match('~reasoning|effort~i', $r->body())) {
            unset($body['reasoning'], $body['reasoning_effort']);
            $effort = '';
            $r = $send($body);
        }
        if ($r->status() === 400 && $json && preg_match('~response_format|json_object|json mode|text\.format~i', $r->body())) {
            unset($body['response_format'], $body['text']);
            $r = $send($body);
        }
        if ($r->status() === 400 && isset($body['max_tokens']) && str_contains($r->body(), 'max_completion_tokens')) {
            $body['max_completion_tokens'] = $body['max_tokens'];
            unset($body['max_tokens']);
            $r = $send($body);
        }
        if (! $r->successful()) {
            throw new RuntimeException(self::problem($r));
        }
        $j = (array) $r->json();
        $join = fn (array $parts, string $type): string => implode('', array_map(fn ($p) => (($p['type'] ?? $type) === $type && empty($p['thought'])) ? (string) ($p['text'] ?? '') : '', $parts));
        [$text, $in, $out, $cut] = match ($code) {
            'openai' => [implode("\n", array_filter(array_map(fn ($o) => ($o['type'] ?? '') === 'message' ? $join($o['content'] ?? [], 'output_text') : '', $j['output'] ?? []))),
                $j['usage']['input_tokens'] ?? null, $j['usage']['output_tokens'] ?? null, ($j['status'] ?? '') === 'incomplete'],
            'claude' => [$join($j['content'] ?? [], 'text'), $j['usage']['input_tokens'] ?? null, $j['usage']['output_tokens'] ?? null, ($j['stop_reason'] ?? '') === 'max_tokens'],
            'gemini' => [$join($j['candidates'][0]['content']['parts'] ?? [], 'text'), $j['usageMetadata']['promptTokenCount'] ?? null,
                isset($j['usageMetadata']) ? ($j['usageMetadata']['candidatesTokenCount'] ?? 0) + ($j['usageMetadata']['thoughtsTokenCount'] ?? 0) : null, ($j['candidates'][0]['finishReason'] ?? '') === 'MAX_TOKENS'],
            default => [is_array($c = $j['choices'][0]['message']['content'] ?? '') ? $join($c, 'text') : (string) $c,
                $j['usage']['prompt_tokens'] ?? null, $j['usage']['completion_tokens'] ?? null, ($j['choices'][0]['finish_reason'] ?? '') === 'length'],
        };
        $text = trim((string) preg_replace('~^\s*<think>.*?</think>~s', '', $text));
        if ($text === '' && ! $cut) {
            throw new RuntimeException('Model boş yanıt verdi.');
        }

        return ['text' => $text, 'in' => $in, 'out' => $out, 'cost' => is_numeric($j['usage']['cost'] ?? null) ? (float) $j['usage']['cost'] : null, 'cut' => $cut, 'effort' => $effort];
    }

    /** Panelin kendi ekranlari icin varsayilan metin modeli ("saglayici|model"). */
    public static function defaultModel(): string
    {
        return Settings::get('ai.default_model') ?: 'openai|gpt-6.2-sol';
    }

    public static function ready(): bool
    {
        return (AiKeys::keys()[strtok(self::defaultModel(), '|')]['secret'] ?? '') !== '';
    }

    /**
     * Sayfa beklerken tek yanit (web sunucusu 60 sn sessizlikte keser).
     *
     * @param  array<int, array{role: string, content: string}>  $messages
     * @return array{text: string, model: string}
     */
    public static function text(array $messages, int $max, bool $json = false): array
    {
        [$code, $model] = explode('|', self::defaultModel(), 2);

        return ['text' => self::ask($code, $model, $messages, $max, 'low', null, $json, 55)['text'], 'model' => $model];
    }

    private static function problem(Response $r): string
    {
        $m = $r->json('error.message') ?? $r->json('message') ?? $r->json('detail') ?? $r->json('error') ?? '';
        $m = is_string($m) ? $m : (string) json_encode($m, JSON_UNESCAPED_UNICODE);

        // Saglayicilar hata metninde anahtarin bir kismini geri yazabilir.
        return 'HTTP '.$r->status().($m !== '' ? ': '.mb_substr((string) preg_replace('~(sk|gsk|key|AIza|nvapi)[-_*A-Za-z0-9]{6,}~', '***', $m), 0, 400) : '');
    }
}
