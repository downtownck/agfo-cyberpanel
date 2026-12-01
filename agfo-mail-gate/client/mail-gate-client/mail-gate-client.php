<?php
/**
 * Plugin Name:       Mail Gate Client
 * Description:       Sunucudaki Mail Gate servisi üzerinden bu sitenin alan adındaki e-posta hesaplarını yönetir (ekle, kapat, şifre).
 * Version:           1.0.1
 * Requires at least: 6.0
 * Requires PHP:      7.4
 * License:           GPL-2.0-or-later
 * Text Domain:       mail-gate-client
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit;
}

define( 'MGC_VERSION', '1.0.1' );

final class Mail_Gate_Client {
	const OPT  = 'mail_gate_client';
	const CAP  = 'manage_mail_accounts';
	const SLUG = 'mail-gate-accounts';

	public static function init() {
		add_action( 'admin_menu', array( __CLASS__, 'menu' ) );
		add_action( 'admin_post_mgc_action', array( __CLASS__, 'handle' ) );
	}

	public static function activate() {
		$role = get_role( 'administrator' );
		if ( $role && ! $role->has_cap( self::CAP ) ) {
			$role->add_cap( self::CAP );
		}
	}

	private static function opts() {
		$o = get_option( self::OPT, array() );
		$o = is_array( $o ) ? $o : array();
		if ( defined( 'MAIL_GATE_KEY' ) && MAIL_GATE_KEY ) {
			$o['key'] = MAIL_GATE_KEY;
		}
		return wp_parse_args( $o, array( 'key' => '', 'endpoint' => 'http://127.0.0.1:18127' ) );
	}

	public static function menu() {
		add_menu_page( 'E-posta Hesapları', 'E-posta Hesapları', self::CAP, self::SLUG, array( __CLASS__, 'page' ), 'dashicons-email-alt', 71 );
		add_submenu_page( self::SLUG, 'E-posta Hesapları', 'Hesaplar', self::CAP, self::SLUG, array( __CLASS__, 'page' ) );
		if ( is_dir( WP_CONTENT_DIR . '/snappymail' ) ) {
			add_submenu_page( self::SLUG, 'Webmail', 'Webmail', self::CAP, 'mail-gate-webmail', '__return_null' );
			add_action( 'admin_head', array( __CLASS__, 'webmail_link' ) );
		}
	}

	/** Webmail alt menüsü doğrudan yeni sekmede webmail'i açar. */
	public static function webmail_link() {
		$url = content_url( 'snappymail/' );
		echo '<script>document.addEventListener("DOMContentLoaded",function(){var a=document.querySelector(\'#adminmenu a[href$="page=mail-gate-webmail"]\');if(a){a.href=' . wp_json_encode( $url ) . ';a.target="_blank";a.rel="noopener";}});</script>';
	}

	/** Mail Gate isteği. */
	private static function call( $op, array $body = array() ) {
		$o = self::opts();
		if ( '' === $o['key'] ) {
			return new WP_Error( 'mgc_key', 'Bağlantı anahtarı tanımlı değil.' );
		}
		$user = wp_get_current_user();
		$r    = wp_remote_post(
			untrailingslashit( $o['endpoint'] ) . '/v1/' . $op,
			array(
				'timeout' => 40,
				'headers' => array(
					'Content-Type'      => 'application/json',
					'X-Mail-Gate-Key'   => $o['key'],
					'X-Mail-Gate-Actor' => $user && $user->exists() ? $user->user_login : 'system',
				),
				'body'    => wp_json_encode( $body ? $body : new stdClass() ), // CHANGED: 1.0.1 empty body must be a JSON object, not [].
			)
		);
		if ( is_wp_error( $r ) ) {
			return new WP_Error( 'mgc_down', 'Mail Gate servisine ulaşılamadı.' );
		}
		$data = json_decode( wp_remote_retrieve_body( $r ), true );
		if ( ! is_array( $data ) || empty( $data['ok'] ) ) {
			return new WP_Error( 'mgc_err', is_array( $data ) && ! empty( $data['error'] ) ? (string) $data['error'] : 'İşlem başarısız.' );
		}
		return isset( $data['result'] ) ? $data['result'] : array();
	}

	private static function back( $type, $msg ) {
		set_transient( 'mgc_flash_' . get_current_user_id(), array( $type, $msg ), 60 );
		wp_safe_redirect( admin_url( 'admin.php?page=' . self::SLUG ) );
		exit;
	}

	public static function handle() {
		if ( ! current_user_can( self::CAP ) ) {
			wp_die( 'Yetkiniz yok.' );
		}
		check_admin_referer( 'mgc_action' );
		$do = isset( $_POST['do'] ) ? sanitize_key( wp_unslash( $_POST['do'] ) ) : '';

		if ( 'save_key' === $do ) {
			if ( ! current_user_can( 'manage_options' ) ) {
				wp_die( 'Yetkiniz yok.' );
			}
			$key = isset( $_POST['key'] ) ? trim( sanitize_text_field( wp_unslash( $_POST['key'] ) ) ) : '';
			$o   = get_option( self::OPT, array() );
			$o   = is_array( $o ) ? $o : array();
			$o['key'] = $key;
			update_option( self::OPT, $o, false );
			self::back( 'success', '' === $key ? 'Anahtar kaldırıldı.' : 'Anahtar kaydedildi.' );
		}

		if ( 'create' === $do ) {
			$local = isset( $_POST['local'] ) ? strtolower( trim( sanitize_text_field( wp_unslash( $_POST['local'] ) ) ) ) : '';
			$dom   = isset( $_POST['domain'] ) ? strtolower( trim( sanitize_text_field( wp_unslash( $_POST['domain'] ) ) ) ) : '';
			$pw    = isset( $_POST['password'] ) ? (string) wp_unslash( $_POST['password'] ) : '';
			$r     = self::call( 'create', array( 'local' => $local, 'domain' => $dom, 'password' => $pw ) );
			if ( is_wp_error( $r ) ) {
				self::back( 'error', $r->get_error_message() );
			}
			self::back( 'success', $r['address'] . ' oluşturuldu.' );
		}

		if ( 'password' === $do ) {
			$addr = isset( $_POST['address'] ) ? sanitize_email( wp_unslash( $_POST['address'] ) ) : '';
			$pw   = isset( $_POST['password'] ) ? (string) wp_unslash( $_POST['password'] ) : '';
			$r    = self::call( 'password', array( 'address' => $addr, 'password' => $pw ) );
			if ( is_wp_error( $r ) ) {
				self::back( 'error', $r->get_error_message() );
			}
			self::back( 'success', $addr . ' şifresi değiştirildi.' );
		}

		if ( 'delete' === $do ) {
			$addr    = isset( $_POST['address'] ) ? sanitize_email( wp_unslash( $_POST['address'] ) ) : '';
			$confirm = isset( $_POST['confirm'] ) ? strtolower( trim( sanitize_text_field( wp_unslash( $_POST['confirm'] ) ) ) ) : '';
			if ( '' === $addr || $confirm !== strtolower( $addr ) ) {
				self::back( 'error', 'Onay için adresi aynen yazın.' );
			}
			$r = self::call( 'delete', array( 'address' => $addr ) );
			if ( is_wp_error( $r ) ) {
				self::back( 'error', $r->get_error_message() );
			}
			self::back( 'success', $addr . ' kapatıldı.' );
		}

		self::back( 'error', 'Bilinmeyen işlem.' );
	}

	public static function page() {
		if ( ! current_user_can( self::CAP ) ) {
			wp_die( 'Yetkiniz yok.' );
		}
		$flash = get_transient( 'mgc_flash_' . get_current_user_id() );
		delete_transient( 'mgc_flash_' . get_current_user_id() );
		$o    = self::opts();
		$list = '' === $o['key'] ? new WP_Error( 'mgc_key', 'Bağlantı anahtarı tanımlı değil.' ) : self::call( 'list' );
		$post = esc_url( admin_url( 'admin-post.php' ) );
		$nonce = wp_nonce_field( 'mgc_action', '_wpnonce', true, false ) . '<input type="hidden" name="action" value="mgc_action">';

		echo '<style>
.mgc{max-width:960px}.mgc a{text-decoration:none!important}.mgc a:hover{color:#135e96}
.mgc-card{background:#fff;border:1px solid #dcdcde;border-radius:10px;padding:16px 20px;margin:16px 0}
.mgc-table{width:100%;border-collapse:collapse}.mgc-table th,.mgc-table td{padding:10px 8px;border-bottom:1px solid #f0f0f1;text-align:left;vertical-align:top}
.mgc-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.mgc-row input[type=text],.mgc-row input[type=password]{min-width:180px}
.mgc details summary{cursor:pointer;color:#2271b1;display:inline-block;margin-right:14px}.mgc details[open]{margin:8px 0}
.mgc-badge{display:inline-block;font-size:11px;padding:2px 8px;border-radius:99px;background:#f0f6fc;color:#135e96;margin-left:6px}
.mgc-danger summary{color:#b32d2e}.mgc-domain{color:#50575e}
</style>';
		echo '<div class="wrap mgc"><h1>E-posta Hesapları</h1>';
		if ( is_array( $flash ) ) {
			echo '<div class="notice notice-' . ( 'success' === $flash[0] ? 'success' : 'error' ) . ' is-dismissible"><p>' . esc_html( $flash[1] ) . '</p></div>';
		}

		if ( is_wp_error( $list ) ) {
			echo '<div class="notice notice-error"><p>' . esc_html( $list->get_error_message() ) . '</p></div>';
		} else {
			$domains   = isset( $list['domains'] ) ? (array) $list['domains'] : array();
			$protected = isset( $list['protected'] ) ? (array) $list['protected'] : array();
			$users     = isset( $list['users'] ) ? (array) $list['users'] : array();

			echo '<div class="mgc-card"><h2>Yeni hesap</h2><form method="post" action="' . $post . '" class="mgc-row" autocomplete="off">' . $nonce . '<input type="hidden" name="do" value="create">';
			echo '<input type="text" name="local" placeholder="kullanıcı" pattern="[a-z0-9][a-z0-9._-]{0,62}" required>';
			if ( count( $domains ) > 1 ) {
				echo '<select name="domain">';
				foreach ( $domains as $d ) {
					echo '<option value="' . esc_attr( $d ) . '">@' . esc_html( $d ) . '</option>';
				}
				echo '</select>';
			} else {
				echo '<span class="mgc-domain">@' . esc_html( $domains ? $domains[0] : '' ) . '</span><input type="hidden" name="domain" value="' . esc_attr( $domains ? $domains[0] : '' ) . '">';
			}
			echo '<input type="text" name="password" class="mgc-pw" placeholder="şifre (en az 10)" minlength="10" required> <button type="button" class="button mgc-gen">Üret</button> <button class="button button-primary">Oluştur</button></form></div>';

			echo '<div class="mgc-card"><h2>Hesaplar <span class="mgc-badge">' . count( $users ) . '</span></h2><table class="mgc-table"><tbody>';
			if ( ! $users ) {
				echo '<tr><td>Hesap yok.</td></tr>';
			}
			foreach ( $users as $u ) {
				$is_p = in_array( $u, $protected, true );
				echo '<tr><td><strong>' . esc_html( $u ) . '</strong>' . ( $is_p ? '<span class="mgc-badge">korumalı</span>' : '' ) . '</td><td>';
				echo '<details><summary>Şifre</summary><form method="post" action="' . $post . '" class="mgc-row" autocomplete="off">' . $nonce . '<input type="hidden" name="do" value="password"><input type="hidden" name="address" value="' . esc_attr( $u ) . '"><input type="text" name="password" class="mgc-pw" placeholder="yeni şifre" minlength="10" required> <button type="button" class="button mgc-gen">Üret</button> <button class="button">Değiştir</button></form></details>';
				if ( ! $is_p ) {
					echo '<details class="mgc-danger"><summary>Kapat</summary><form method="post" action="' . $post . '" class="mgc-row" autocomplete="off">' . $nonce . '<input type="hidden" name="do" value="delete"><input type="hidden" name="address" value="' . esc_attr( $u ) . '"><input type="text" name="confirm" placeholder="' . esc_attr( $u ) . '" required> <button class="button button-link-delete">Kalıcı olarak kapat</button></form></details>';
				}
				echo '</td></tr>';
			}
			echo '</tbody></table></div>';
		}

		if ( current_user_can( 'manage_options' ) && ! defined( 'MAIL_GATE_KEY' ) ) {
			echo '<div class="mgc-card"><details><summary>Bağlantı</summary><form method="post" action="' . $post . '" class="mgc-row" autocomplete="off">' . $nonce . '<input type="hidden" name="do" value="save_key"><input type="password" name="key" placeholder="' . ( '' === $o['key'] ? 'anahtar' : 'kayıtlı — değiştirmek için yeni anahtar' ) . '"> <button class="button">Kaydet</button></form></details></div>';
		}

		echo '<script>document.querySelectorAll(".mgc-gen").forEach(function(b){b.addEventListener("click",function(){var c="ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789",a=new Uint32Array(16),s="";crypto.getRandomValues(a);for(var i=0;i<a.length;i++){s+=c[a[i]%c.length];}var f=b.parentNode.querySelector(".mgc-pw");if(f){f.value=s;f.select();}});});</script>';
		echo '</div>';
	}
}

register_activation_hook( __FILE__, array( 'Mail_Gate_Client', 'activate' ) );
Mail_Gate_Client::init();
