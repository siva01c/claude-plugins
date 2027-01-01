<?php

/**
 * @file
 * Test fixture for rules/drupal-http-client.yml — run with `semgrep --test rules/`.
 *
 * Every `ruleid:` comment marks the next line as a line the rule must report,
 * every `ok:` comment marks the next line as one it must not report.
 */

namespace Drupal\fixture\Client;

use Drupal\Core\Form\FormStateInterface;
use GuzzleHttp\ClientInterface;
use Symfony\Component\HttpFoundation\Request;

/**
 * Requests to a URL nobody checked.
 */
class UnguardedClient {

  const BASE_URL = 'https://api.example.com/v1';

  public function __construct(protected ClientInterface $httpClient) {}

  public function parameter(string $method, string $url, array $options) {
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request($method, $url, $options);
  }

  public function typedReturn(string $feedUrl): string {
    // ruleid: drupal-http-client-without-url-guard
    return (string) $this->httpClient->get($feedUrl)->getBody();
  }

  public function fromConfig() {
    $endpoint = $this->configFactory->get('fixture.settings')->get('endpoint');
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->post($endpoint, ['json' => []]);
  }

  public function fromSettingsProvider() {
    $target = $this->provider->getSettingValue('notification_address');
    if (!$target) {
      return NULL;
    }
    try {
      // ruleid: drupal-http-client-without-url-guard
      return $this->httpClient->request('POST', $target, ['json' => []]);
    }
    catch (\Exception $e) {
      return NULL;
    }
  }

  public function fromConfigurationGetter() {
    $target = $this->getConfiguration()['address'] ?? '';
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $target);
  }

  public function fromPluginConfiguration() {
    $target = $this->configuration['url'] ?? '';
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $target);
  }

  public function fromRequest(Request $request) {
    $target = $request->query->get('target');
    // ruleid: drupal-http-client-without-url-guard
    return \Drupal::httpClient()->get($target);
  }

  public function fromJsonBody(Request $request) {
    $payload = json_decode($request->getContent(), TRUE);
    $target = $payload['target'];
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $target);
  }

  public function fromCurrentRequestBody() {
    $target = $this->requestStack->getCurrentRequest()->getContent();
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $target);
  }

  public function fromRequestGetter(Request $request) {
    $target = $request->get('target');
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $target);
  }

  public function fromAllQueryValues(Request $request) {
    $values = $request->query->all();
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $values['target']);
  }

  public function fromAllBodyValues(Request $request) {
    $values = $request->request->all();
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $values['target']);
  }

  public function fromRequestArray(Request $request) {
    $values = $request->toArray();
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $values['target']);
  }

  public function fromRequestPayload(Request $request) {
    $target = $request->getPayload()->get('target');
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $target);
  }

  public function contentOfAnotherObject() {
    $target = $this->template->getContent();
    // ok: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $target);
  }

  public function fromForm(array &$form, FormStateInterface $form_state) {
    $target = trim($form_state->getValue('feed'));
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $target, ['timeout' => 5]);
  }

  public function hostFromConfig(string $url) {
    $address = 'https://' . $url . '/status';
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $address);
  }

  public function fromFormValues(array &$form, FormStateInterface $form_state) {
    $values = $form_state->getValues();
    $target = $values['feed'];
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $target);
  }

  public function interpolatedHost(string $url) {
    $address = "https://{$url}/v1/" . $this->resource;
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $address);
  }

  public function interpolatedPath(string $endpoint) {
    $address = "https://api.example.com/v1/{$endpoint}";
    // ok: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $address);
  }

  public function literal() {
    // ok: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', 'https://api.example.com/v1/items');
  }

  public function constant() {
    // ok: drupal-http-client-without-url-guard
    return $this->httpClient->get(self::BASE_URL);
  }

  public function fixedHost(string $endpoint) {
    $address = 'https://api.example.com/v1/' . $endpoint;
    // ok: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $address);
  }

  public function fixedHostConstant(string $endpoint) {
    $address = self::BASE_URL . '/' . $endpoint;
    // ok: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $address);
  }

  public function notAnHttpClient(string $url) {
    // ok: drupal-http-client-without-url-guard
    return $this->cache->get($url);
  }

}

/**
 * Requests to a URL that went through a guard, or through one too late.
 */
class GuardedClient {

  public function __construct(
    protected ClientInterface $httpClient,
    protected UrlSafetyChecker $urlSafety,
  ) {}

  public function guarded(string $url) {
    $this->urlSafety->assertSafe($url);
    // ok: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $url);
  }

  public function guardedInItsOwnTry(string $url) {
    try {
      $this->urlSafety->assertSafe($url);
    }
    catch (\InvalidArgumentException $e) {
      throw new \RuntimeException('The URL is not allowed.');
    }
    try {
      // ok: drupal-http-client-without-url-guard
      return $this->httpClient->request('GET', $url, ['allow_redirects' => FALSE]);
    }
    catch (\Exception $e) {
      return NULL;
    }
  }

  public function guardedByCondition(string $endpoint) {
    if (!$this->isAllowedEndpoint($endpoint)) {
      return NULL;
    }
    $address = rtrim($endpoint, '/') . '/v1/items';
    // ok: drupal-http-client-without-url-guard
    return $this->httpClient->post($address, ['json' => []]);
  }

  public function guardedStatically(string $url) {
    UrlGuard::verify($url);
    // ok: drupal-http-client-without-url-guard
    return $this->httpClient->get($url);
  }

  public function otherUrlGuarded(string $url, string $callbackUrl) {
    $this->urlSafety->assertSafe($url);
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->post($callbackUrl, ['json' => []]);
  }

  public function guardedTooLate(string $url) {
    // ruleid: drupal-http-client-without-url-guard
    $response = $this->httpClient->request('GET', $url);
    $this->urlSafety->assertSafe($url);
    return $response;
  }

  public function syntaxCheckOnly(string $url) {
    if (!UrlHelper::isValid($url, TRUE)) {
      return NULL;
    }
    // ruleid: drupal-http-client-without-url-guard
    return $this->httpClient->request('GET', $url);
  }

}
