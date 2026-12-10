python src/core/experiments/run_ai_judge.py
[1/50] Evaluating: What is AI engineering?
Traceback (most recent call last):
  File "B:\python\hybrid_search\src\core\experiments\run_ai_judge.py", line 323, in <module>
    run_benchmark(args.api, args.top_k, args.alpha, args.limit, use_llm_judge=not args.no_llm, direct=args.direct)
    ~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "B:\python\hybrid_search\src\core\experiments\run_ai_judge.py", line 216, in run_benchmark
    comp = post_json(compare_url, {"query": query, "top_k": top_k, "alpha": alpha})
  File "B:\python\hybrid_search\src\core\experiments\run_ai_judge.py", line 45, in post_json
    with urllib.request.urlopen(req, timeout=timeout) as resp:
         ~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\Saboor\miniconda3\Lib\urllib\request.py", line 189, in urlopen
    return opener.open(url, data, timeout)
           ~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\Saboor\miniconda3\Lib\urllib\request.py", line 495, in open
    response = meth(req, response)
  File "C:\Users\Saboor\miniconda3\Lib\urllib\request.py", line 604, in http_response
    response = self.parent.error(
        'http', request, response, code, msg, hdrs)
  File "C:\Users\Saboor\miniconda3\Lib\urllib\request.py", line 533, in error
    return self._call_chain(*args)
           ~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\Saboor\miniconda3\Lib\urllib\request.py", line 466, in _call_chain
    result = func(*args)
  File "C:\Users\Saboor\miniconda3\Lib\urllib\request.py", line 613, in http_error_default
    raise HTTPError(req.full_url, code, msg, hdrs, fp)
urllib.error.HTTPError: HTTP Error 503: Service Unavailable
