from playwright.sync_api import sync_playwright
errs=[]
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome')
    pg=b.new_page(viewport={'width':390,'height':844})
    pg.on('pageerror',lambda e:errs.append(str(e))); pg.on('console',lambda m:m.type=='error' and errs.append(m.text))
    pg.goto('http://localhost:5199/'); pg.wait_for_timeout(1200)
    for k in '1234': pg.click(f'.pad button:text-is("{k}")')
    pg.wait_for_timeout(800)
    row=pg.locator('.card .item:has-text("Cash")').first
    print('before:', row.inner_text().replace('\n',' | '))
    row.click(); pg.wait_for_timeout(300)
    pg.click('.sheet button:has-text("Edit name, type or currency")'); pg.wait_for_timeout(300)
    pg.select_option('.sheet select >> nth=0','JPY')
    pg.screenshot(path='/tmp/shots/cur-form.png')
    pg.click('.sheet button:text-is("Save")'); pg.wait_for_timeout(700)
    print('after:', pg.locator('.card .item:has-text("Cash")').first.inner_text().replace('\n',' | '))
    b.close()
print('ERRORS:',errs[:5])
