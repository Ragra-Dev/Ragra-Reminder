(function () {
  'use strict';

  // This timer is shared by the chat thread and the dashboard's unread badge.
  window.ragraPoll = function (options) {
    var delay = options.interval;
    var timer = null;
    var activeRequest = null;
    var refreshPending = false;
    var paused = false;
    var pageActive = true;
    var signedOut = false;

    function canPoll() {
      return pageActive && !paused && !signedOut && !document.hidden;
    }

    function clearTimer() {
      if (timer !== null) clearTimeout(timer);
      timer = null;
    }

    function stop() {
      clearTimer();
      refreshPending = false;
      if (activeRequest) activeRequest.abort();
    }

    function backOff() {
      delay = Math.min(delay * 2, options.maxInterval);
    }

    function schedule() {
      if (canPoll()) timer = setTimeout(poll, delay);
    }

    async function poll() {
      clearTimer();
      if (!canPoll() || activeRequest) return;
      var request = new AbortController();
      activeRequest = request;
      var deadline = setTimeout(function () {
        if (!request.signal.aborted) {
          backOff();
          request.abort();
        }
      }, 12000);
      try {
        var response = await fetch(options.url(), {
          headers: { 'Accept': 'application/json' },
          signal: request.signal
        });
        if (request.signal.aborted) return;
        if (response.status === 401 || response.status === 403) {
          signedOut = true;
          return;
        }
        if (!response.ok) throw new Error('Poll failed');
        var data = await response.json();
        if (canPoll() && !request.signal.aborted) {
          if (options.onData(data)) delay = options.interval;
          else backOff();
        }
      } catch (error) {
        if (!request.signal.aborted) backOff();
      } finally {
        clearTimeout(deadline);
        activeRequest = null;
        if (refreshPending) {
          refreshPending = false;
          if (canPoll()) poll();
        } else {
          schedule();
        }
      }
    }

    function refresh() {
      if (!canPoll()) return;
      delay = options.interval;
      clearTimer();
      if (activeRequest) refreshPending = true;
      else poll();
    }

    document.addEventListener('visibilitychange', function () {
      if (document.hidden) stop();
      else refresh();
    });
    window.addEventListener('pagehide', function () { pageActive = false; stop(); });
    window.addEventListener('pageshow', function (event) {
      if (event.persisted) { pageActive = true; refresh(); }
    });

    if (options.immediate) refresh();
    else schedule();

    return {
      refresh: refresh,
      pause: function () { paused = true; stop(); },
      resume: function () {
        paused = false;
        delay = options.interval;
        if (!activeRequest) { clearTimer(); schedule(); }
      }
    };
  };
}());
