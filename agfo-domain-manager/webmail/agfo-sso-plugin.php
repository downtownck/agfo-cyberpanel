<?php
/**
 * AGFO SSO — Domain Center one-time webmail login.
 * A login whose password is the server-side master password signs in to IMAP/SMTP
 * as "<address>*<master user>" (Dovecot master user) while the account shows the real address.
 */
class AgfoSsoPlugin extends \RainLoop\Plugins\AbstractPlugin
{
	const
		NAME = 'AGFO SSO',
		AUTHOR = 'AGFO',
		VERSION = '1.0',
		RELEASE = '2026-12-03',
		REQUIRED = '2.36.0',
		CATEGORY = 'Login',
		LICENSE = 'MIT',
		DESCRIPTION = 'Domain Center tek kullanımlık giriş';

	public function Init() : void
	{
		$this->addHook('login.credentials', 'Credentials');
	}

	public function Credentials(string &$sEmail, string &$sImapUser, string &$sPassword, string &$sSmtpUser) : void
	{
		$file = \APP_DATA_FOLDER_PATH . 'agfo-sso.json';
		$cfg = \is_file($file) ? \json_decode((string) \file_get_contents($file), true) : null;
		if (!\is_array($cfg) || empty($cfg['master_user']) || empty($cfg['master_password'])) {
			return;
		}
		if (!\hash_equals((string) $cfg['master_password'], $sPassword) || \str_contains($sEmail, '*')) {
			return;
		}
		$sImapUser = $sEmail . '*' . $cfg['master_user'];
		$sSmtpUser = $sImapUser;
	}
}
