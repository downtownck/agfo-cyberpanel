<?php
/**
 * AGFO SSO — Domain Center one-time webmail login.
 * A login whose password is the server-side master password signs in to IMAP/SMTP
 * as "<address>*<master user>" (Dovecot master user) while the account shows the real address.
 *
 * Mailboxes kept at Purelymail open here too: agfo-dis.json (written by agfo-sso.php) names the domains whose
 * mail lives there and, for single addresses, a hash of the password Domain Center signed in with.
 */
class AgfoSsoPlugin extends \RainLoop\Plugins\AbstractPlugin
{
	const
		NAME = 'AGFO SSO',
		AUTHOR = 'AGFO',
		VERSION = '1.1',
		RELEASE = '2026-12-27',
		REQUIRED = '2.36.0',
		CATEGORY = 'Login',
		LICENSE = 'MIT',
		DESCRIPTION = 'Domain Center tek kullanımlık giriş';

	public function Init() : void
	{
		$this->addHook('login.credentials', 'Credentials');
		$this->addHook('imap.before-connect', 'Imap');
		$this->addHook('smtp.before-connect', 'Smtp');
	}

	private const PURELY = '#purelymail';

	private function outside(string $sEmail, string $sPassword) : bool
	{
		$file = \APP_DATA_FOLDER_PATH . 'agfo-dis.json';
		$list = \is_file($file) ? \json_decode((string) \file_get_contents($file), true) : null;
		if (!\is_array($list)) {
			return false;
		}
		$sEmail = \strtolower($sEmail);
		$hash = (string) ($list['emails'][$sEmail] ?? '');
		return ('' !== $hash && \hash_equals($hash, \hash('sha256', $sEmail . "\n" . $sPassword)))
			|| \in_array(\substr((string) \strrchr($sEmail, '@'), 1), (array) ($list['domains'] ?? []), true);
	}

	private function route(\MailSo\Net\ConnectSettings $oSettings, string $sUser, string $sHost, int $iPort) : void
	{
		if (!\str_ends_with($sUser, self::PURELY)) {
			return;
		}
		$oSettings->username = \substr($sUser, 0, -\strlen(self::PURELY));
		$oSettings->host = $sHost;
		$oSettings->port = $iPort;
		$oSettings->type = \MailSo\Net\Enumerations\ConnectionSecurityType::SSL;
		$oSettings->ssl->verify_peer = true;
		$oSettings->ssl->verify_peer_name = true;
	}

	public function Imap($oAccount, $oClient, $oSettings) : void
	{
		$this->route($oSettings, $oAccount->ImapUser(), 'imap.purelymail.com', 993);
	}

	public function Smtp($oAccount, $oClient, $oSettings) : void
	{
		$this->route($oSettings, $oAccount->SmtpUser(), 'smtp.purelymail.com', 465);
	}

	public function Credentials(string &$sEmail, string &$sImapUser, string &$sPassword, string &$sSmtpUser) : void
	{
		if (\str_contains($sEmail, '*') || \str_contains($sEmail, '#')) {
			return;
		}
		$file = \APP_DATA_FOLDER_PATH . 'agfo-sso.json';
		$cfg = \is_file($file) ? \json_decode((string) \file_get_contents($file), true) : null;
		if (!\is_array($cfg) || empty($cfg['master_user']) || empty($cfg['master_password'])
			|| !\hash_equals((string) $cfg['master_password'], $sPassword)) {
			if ($this->outside($sEmail, $sPassword)) {
				$sImapUser = $sSmtpUser = $sEmail . self::PURELY;
			}
			return;
		}
		$sImapUser = $sEmail . '*' . $cfg['master_user'];
		$sSmtpUser = $sImapUser;
	}
}
