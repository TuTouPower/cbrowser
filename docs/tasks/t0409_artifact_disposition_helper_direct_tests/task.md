# Task spec

## 背景

- 来源：t0408 review minor `t0408_gen_f0001`。
- 内容：`tests/unit/test_t0408_artifact_download_filename.py` 的头注入用例经由上传接口触发，元数据已被 `sanitize_filename` 清洗，未直接覆盖 `_attachment_content_disposition` 处理引号、反斜线、控制字符与全空白回退的分支。补充对该响应头构造函数的直接单测，或将现有用例重命名为准确描述上传清洗后路径，确保测试名称与覆盖面一致。
